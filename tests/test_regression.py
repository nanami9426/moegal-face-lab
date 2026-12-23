"""验证回归检查会发现局部画面变化、缺帧、输入变化和运行失败。"""

from __future__ import annotations

import io
import json
import tempfile
import unittest
import zipfile
from pathlib import Path

import numpy as np
from PIL import Image

from facelab.regression import FIXTURE, _frames, _pixels, compare


def _png(rgb: np.ndarray) -> bytes:
    """把合成像素编码为内存中的测试帧。"""
    data = io.BytesIO()
    Image.fromarray(rgb).save(data, format="PNG")
    return data.getvalue()


class RegressionTests(unittest.TestCase):
    """测试不依赖角色模型、UE 或真实截图。"""

    def test_baseline(self) -> None:
        """验证发布样本数量、两组模型面数和关节信息。"""
        fixture = json.loads(FIXTURE.read_bytes())
        for role, count in (("char01", 259738), ("char02", 267756)):
            ref = fixture["characters"][role]
            model = ref["model"]
            self.assertEqual(sum(m["triangles"] for m in model["surfaces"]), count)
            self.assertEqual(len(model["skeleton"]["joints"]), 23)
            self.assertEqual(model["weights"][1]["used_joints"], ["Head"])
            self.assertEqual(len(set(model["morphs"]["names"])), 38)
            names = set(ref["screens"]["frames"])
            for style in ("Custom_", "MToon_"):
                self.assertEqual(sum(k.startswith(style) for k in names), 26)

    def test_local_change(self) -> None:
        """允许轻微全屏波动，同时识别会被全图均值稀释的局部错误。"""
        pixels = np.zeros((500, 500, 3), dtype=np.uint8)
        original = _png(pixels)
        self.assertTrue(_pixels(original, _png(pixels + 1), (500, 500))["passed"])
        pixels[5:25, 5:25] = 160
        result = _pixels(original, _png(pixels), (500, 500))
        self.assertFalse(result["passed"])
        self.assertEqual(result["exceeded"], ["tile_mae"])
        self.assertRaises(ValueError, _pixels, original, original, (100, 100))

    def test_title_is_still_measured(self) -> None:
        """面板标题采用固定参考，实测画面的标题被破坏仍须报警。"""
        pixels = np.zeros((100, 200, 3), dtype=np.uint8)
        original = _png(pixels)
        self.assertFalse(_pixels(original, original, (200, 100), panel=True)["passed"])
        with Image.open(FIXTURE.with_name("panel-title.png")) as title:
            pixels[55:83, 101:154] = np.asarray(title)
        result = _pixels(original, _png(pixels), (200, 100), panel=True)
        self.assertTrue(result["passed"])
        self.assertGreater(result["raw_mae"], 0)
        self.assertEqual(result["mae"], 0)

    def test_incomplete_and_invalid_frames(self) -> None:
        """缺失、损坏及替换文件不得因总数量相同而通过。"""
        image = _png(np.zeros((100, 100, 3), dtype=np.uint8))
        ref = {"prefix": "UE/", "size": [100, 100], "frames": ["one.png", "two.png"]}
        with tempfile.TemporaryDirectory() as folder, zipfile.ZipFile(io.BytesIO(), "w") as archive:
            root = Path(folder)
            for name in ref["frames"]:
                archive.writestr("UE/" + name, image)
                (root / name).write_bytes(image)
            self.assertTrue(_frames(root, archive, ref)["passed"])
            (root / "one.png").rename(root / "other.png")
            (root / "two.png").write_bytes(b"not a PNG")
            result = _frames(root, archive, ref)
            self.assertFalse(result["passed"])
            self.assertEqual(result["missing"], ["one.png"])
            self.assertEqual(result["extra"], ["other.png"])
            self.assertEqual(result["failed"], ["two.png"])

    def test_errors_are_independent(self) -> None:
        """作业损坏也应返回可保存的诊断，不能因单项异常跳过其他阶段。"""
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            info = {"review": ["unexpected"], "input_sha256": "changed", "runtime_verified": False}
            (root / "summary.json").write_text(json.dumps(info), encoding="utf-8")
            result = compare("char01", root, root / "missing.zip")
            self.assertFalse(result["passed"])
            self.assertEqual(result["review"]["added"], ["unexpected"])
            names = {c["name"] for c in result["checks"] if not c["passed"]}
            self.assertTrue(
                {"输入与配置", "人工复核清单", "UE 导入", "运行时绑定", "52 张画面"} <= names
            )
            json.dumps(result, allow_nan=False)


if __name__ == "__main__":
    unittest.main()
