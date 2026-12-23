"""验证预览参数、底层截图校验和结果契约。仅替代 UE 进程调用。"""

import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from engine.ue.Template.MCP import server as ue
from facelab.preview import PRESETS, preview


class PreviewTests(unittest.IsolatedAsyncioTestCase):
    """使用临时工程和纯色 PNG 验证单帧及对照流程。"""

    def setUp(self) -> None:
        """创建底层路径校验要求的文件，无需安装 UE。"""
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        base = Path(temp.name).resolve()
        self.project = base / "AoiLab.uproject"
        self.project.touch()
        self.engine = base / "UE"
        self.runs = base / "runs"
        config = ue.Config(self.project, self.engine, self.runs)
        config.exe.parent.mkdir(parents=True)
        config.exe.touch()
        self.commands: list[list[str]] = []
        self.active = 0
        mock = patch.object(ue, "run_engine", self._fake_engine)
        mock.start()
        self.addCleanup(mock.stop)

    async def _fake_engine(self, config: ue.Config, command: list[str]) -> None:
        """按实际命令写入模拟帧，同时检查并发请求是否被串行处理。"""
        self.active += 1
        self.assertEqual(self.active, 1)
        self.commands.append(command)
        await asyncio.sleep(0)
        token = next(s.split("=", 1)[1] for s in command if s.startswith("-AoiId="))
        config.poses.mkdir(parents=True, exist_ok=True)
        color = "white" if "-AoiToon=1" in command else "black"
        Image.new("RGB", ue.FRAME, color).save(config.poses / f"{token}.png")
        self.active -= 1

    async def test_presets_and_overrides(self) -> None:
        """核对默认风格、实际 UE 选项和预设隔离。"""
        expected = {
            "front": ["-AoiMood=0", "-AoiYaw=0"],
            "profile": ["-AoiYaw=-90"],
            "eyes_half": ["-AoiBlinkR=0.5", "-AoiBlinkL=0.5"],
            "smile_talk": ["-AoiMood=1", "-AoiVoice=1"],
            "wink": ["-AoiMood=5"],
        }
        for preset, flags in expected.items():
            result = await preview(self.project, self.engine, self.runs, preset)
            self.assertTrue(result["ok"])
            self.assertTrue(Path(result["preview"]).is_file())
            self.assertEqual(result, json.loads(Path(result["result"]).read_bytes()))
            for flag in ["-AoiToon=1", "-AoiFollow=0", "-AoiSpan=23", *flags]:
                self.assertIn(flag, self.commands[-1])
        options = {"mode": "custom", "yaw": 90, "follow": True, "iris_scale": -0.25}
        result = await preview(self.project, self.engine, self.runs, options=options)
        self.assertEqual(result["parameters"]["mode"], "custom")
        self.assertIn("-AoiIrisScale=-0.25", self.commands[-1])
        self.assertEqual(PRESETS["front"]["mode"], "mtoon")
        self.assertNotIn("base64", json.dumps(result, allow_nan=False))

    async def test_compare(self) -> None:
        """验证两次渲染共享同一动作，并使用底层真实的像素差异统计。"""
        result = await preview(self.project, self.engine, self.runs, "compare", {"voice": "E"})
        self.assertEqual((result["left"], result["right"]), ("custom", "mtoon"))
        self.assertEqual((result["width"], result["height"]), (2560, 800))
        self.assertEqual(result["metrics"]["changed_pixels"], 1280 * 800)
        self.assertTrue(Path(result["difference"]).is_file())
        self.assertEqual(result, json.loads(Path(result["result"]).read_bytes()))
        self.assertEqual(len(self.commands), 2)
        for index, command in enumerate(self.commands):
            self.assertIn("-AoiVoice=4", command)
            self.assertIn(f"-AoiToon={index}", command)

    async def test_rejected_before_launch(self) -> None:
        """拒绝越界值、引擎路径与额外命令行参数，且不产生运行目录。"""
        for preset, options in [
            ("unknown", {}),
            ("front", []),
            ("compare", {"mode": "custom"}),
            ("front", {"yaw": -91}),
            ("front", {"weight": float("nan")}),
            ("front", {"light": True}),
            ("front", {"follow": 1}),
            ("front", {"project": "other.uproject"}),
            ("front", {"argv": ["-ExecCmds"]}),
        ]:
            with self.subTest(preset=preset, options=options), self.assertRaises(ValueError):
                await preview(self.project, self.engine, self.runs, preset, options)
        with self.assertRaises(ValueError):
            await preview(self.project.with_name("other.uproject"), self.engine, self.runs)
        self.assertFalse(self.commands)
        self.assertFalse(self.runs.exists())

    async def test_queue(self) -> None:
        """两个同时发起的预览应顺序渲染并分开保存。"""
        a, b = await asyncio.gather(
            *(preview(self.project, self.engine, self.runs) for _ in range(2))
        )
        self.assertNotEqual(a["id"], b["id"])
        self.assertEqual(len(self.commands), 2)

    async def test_missing_output(self) -> None:
        """UE 未输出 PNG 时向上传递错误，保留失败记录。"""
        with patch.object(ue, "run_engine", return_value=None), self.assertRaises(RuntimeError):
            await preview(self.project, self.engine, self.runs)
        result = next(self.runs.glob("*/result.json"))
        self.assertFalse(json.loads(result.read_bytes())["ok"])
