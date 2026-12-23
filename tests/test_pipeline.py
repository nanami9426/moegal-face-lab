"""不启动 UE 的依赖、隔离与失败路径验证。"""

import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from typing import get_args
from unittest.mock import patch

from facelab import api, jobs
from facelab.config import Settings, load, read, save
from facelab.server import Target, service
from facelab.stages import TITLES, commands, plan


class PipelineTest(unittest.TestCase):
    def setUp(self) -> None:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name).resolve()
        self.source = self.root / "model.glb"
        self.source.write_bytes(b"test input")
        config = self.root / "config.json"
        save(
            config,
            dict(
                characters={"a": {"input": "model.glb", "chin": 0}},
                runs="runs",
                blender="blender.exe",
                ue="ue",
                evidence="evidence.zip",
            ),
        )
        self.cfg = load(config)
        self.token = jobs.create(self.cfg, "a")
        self.job = self.cfg.job(self.token)

    @staticmethod
    def fake(cfg: Settings, job: Path, req: dict, name: str) -> None:
        """只生成调度测试所需的标记文件，实际图像质量由真实回归测试验证。"""
        if name == "preflight":
            (job / "ready").mkdir()
            (job / "ready/Source.glb").write_bytes(b"stage")
            save(job / "ready/preflight.json", {"repairs": []})
        elif name == "partition":
            (job / "partition").mkdir()
            for key in ("regions", "keypoints"):
                (job / f"partition/{key}.png").write_bytes(b"fixture")
            save(job / "partition/result.json", {"review": ["mouth_thin_on_uv0"]})
        else:
            raise AssertionError(name)

    def test_branches(self) -> None:
        self.assertEqual(plan("fit", "morph", 0), ["preflight", "fit"])
        self.assertNotIn("rig", plan("drive", "material", 0))
        self.assertNotIn("chin", plan("full", "morph", 0))
        self.assertIn("chin", plan("full", "morph", 1))
        self.assertIn("verify", plan("full", "morph", 1))
        self.assertNotIn("blend", plan("full", "material", 1))
        self.assertEqual(set(get_args(Target)), set(TITLES))
        for key in TITLES:
            names = plan(key, "morph", 1)
            self.assertEqual(len(set(names)), len(names))
            for name in names:
                self.assertTrue(commands(name, self.cfg, self.job, read(self.job / "request.json")))

    def test_interrupted(self) -> None:
        meta = self.job / "summary.json"
        save(meta, dict(read(meta), state="running", pid=12345))
        with patch.object(api, "_exited", return_value=True):
            self.assertEqual(api.status(self.cfg, self.token)["state"], "failed")
            self.assertEqual(api.catalog(self.cfg)["recent"][0]["state"], "failed")
        self.assertEqual(read(meta)["state"], "running")
        finished = dict(read(meta), state="ok")
        with (
            patch.object(api, "_exited", return_value=True),
            patch.object(api, "read", side_effect=[read(meta), finished]),
        ):
            self.assertEqual(api._progress(meta)["state"], "ok")

    def test_invalid_inputs(self) -> None:
        for bad in ["..", "../../foo", "/tmp", "0" * 17]:
            with self.assertRaises(ValueError):
                self.cfg.job(bad)
        for strength in (float("nan"), 0, 1.1, True):
            with self.assertRaises(ValueError):
                jobs.create(self.cfg, "a", strength=strength)
        with self.assertRaises(ValueError):
            api.build(self.cfg, "unknown")
        with self.assertRaises(ValueError):
            api.build(self.cfg, "a", target="verify", driver="material")

    def test_job_isolation(self) -> None:
        other = jobs.create(self.cfg, "a")
        self.assertNotEqual(self.token, other)
        self.assertEqual(self.cfg.characters["a"].source, self.source)
        self.assertEqual(api.status(self.cfg, self.token)["state"], "new")
        self.assertEqual(len(api.catalog(self.cfg)["recent"]), 2)

    def test_strict_and_resume(self) -> None:
        with self.assertRaises(ValueError):
            jobs.submit(self.cfg, self.token, "partition", single=True)
        with patch.object(jobs, "_execute", side_effect=self.fake) as execute:
            jobs.submit(self.cfg, self.token, "preflight", single=True)
            jobs.submit(self.cfg, self.token, "partition")
            jobs.submit(self.cfg, self.token, "partition")
            self.assertEqual(execute.call_count, 2)
        self.assertEqual(api.status(self.cfg, self.token)["state"], "review")
        (self.job / "partition/regions.png").write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "变化"):
            jobs.submit(self.cfg, self.token, "partition")

    def test_changed_source(self) -> None:
        self.source.write_bytes(b"updated")
        result = api.extend(self.cfg, self.token, "preflight")
        self.assertEqual(result["state"], "failed")
        self.assertFalse((self.job / ".busy").exists())

    def test_concurrent_access(self) -> None:
        lock = self.job / ".busy"
        lock.touch()
        with self.assertRaises(RuntimeError):
            jobs.submit(self.cfg, self.token)
        self.assertTrue(lock.is_file())

    def test_bad_glb_rejected(self) -> None:
        result = api.extend(self.cfg, self.token, "preflight")
        self.assertEqual(result["state"], "failed")
        self.assertIn("单网格", result["next"])
        self.assertTrue(Path(result["log"]).is_file())
        self.assertFalse((self.job / ".busy").exists())

    def test_mcp_descriptions(self) -> None:
        tools = asyncio.run(service(self.cfg).list_tools())
        self.assertEqual(len(tools), 7)
        schema = next(t.inputSchema for t in tools if t.name == "face_build")
        self.assertEqual(schema["required"], ["character"])
        self.assertEqual(schema["properties"]["driver"]["default"], "morph")
        self.assertEqual(schema["properties"]["target"]["default"], "full")
        self.assertNotIn("input", schema["properties"])
        self.assertTrue(json.dumps(api.mcp_config(self.cfg)))

    def test_launch_failure(self) -> None:
        with patch.object(jobs.subprocess, "Popen", side_effect=OSError("模拟失败")):
            result = api.extend(self.cfg, self.token, "preflight", background=True)
        self.assertEqual(result["state"], "failed")
        self.assertFalse((self.job / ".busy").exists())
