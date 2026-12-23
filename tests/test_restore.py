"""用微型 ZIP 验证恢复流程，不读取本机资产。"""

import hashlib
import json
import os
import unittest
import zipfile
from pathlib import Path
from tempfile import TemporaryDirectory

from tools.restore import allowed, restore, sha256


class RestoreTest(unittest.TestCase):
    """每个用例拥有独立的仓库、压缩包和清单。"""

    def setUp(self) -> None:
        """构造两份依赖、一份不允许覆盖的源码以及一个越界成员。"""
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "FaceLab"
        self.engine = self.root / "engine"
        self.archive = self.root.parent / "FaceLabData/Runtime.zip"
        self.archive.parent.mkdir()
        self.file = self.root / "tools/runtime.json"
        self.file.parent.mkdir(parents=True)
        self.first = "rig/node_modules/example/LICENSE.md"
        self.second = "partition/detector/models/model.onnx"
        data = {self.first: b"first", self.second: b"second"}
        with zipfile.ZipFile(self.archive, "w") as package:
            for name, content in data.items():
                package.writestr("FaceLab/" + name, content)
            package.writestr("FaceLab/run.py", b"archive source")
            package.writestr("FaceLab/rig/node_modules/../../unsafe", b"unsafe")
        self.files = {k: hashlib.sha256(v).hexdigest() for k, v in data.items()}
        self.write_manifest()

    def write_manifest(self) -> None:
        """将当前测试数据记录在临时运行时清单中。"""
        meta = {"sha256": sha256(self.archive), "files": self.files}
        self.file.write_text(json.dumps(meta), encoding="utf-8")

    def test_check_is_read_only(self) -> None:
        """缺少文件时只报告失败。"""
        with self.assertRaises(ValueError):
            restore(self.root, check=True)
        self.assertFalse(self.engine.exists())

    def test_recover_only_missing_and_repeat_without_zip(self) -> None:
        """只恢复缺件，现有源码与匹配的文件保持原样。"""
        self.engine.mkdir()
        script = self.engine / "run.py"
        script.write_bytes(b"local")
        self.assertEqual(restore(self.root), (2, 2))
        self.assertEqual(script.read_bytes(), b"local")
        self.assertFalse((self.engine / "unsafe").exists())
        original = (self.engine / self.first).stat().st_mtime_ns
        (self.engine / self.second).unlink()
        other = self.archive.rename(self.root / "custom.zip")
        self.assertEqual(restore(self.root, other), (2, 1))
        self.assertEqual((self.engine / self.first).stat().st_mtime_ns, original)
        self.assertEqual(restore(self.root, check=True), (2, 0))
        self.assertEqual(restore(self.root), (2, 0))

    def test_conflict_aborts_all(self) -> None:
        """已有用户修改时不写入任何缺件。"""
        local = self.engine / self.second
        local.parent.mkdir(parents=True)
        local.write_bytes(b"modified")
        with self.assertRaises(ValueError):
            restore(self.root)
        self.assertEqual(local.read_bytes(), b"modified")
        self.assertFalse((self.engine / self.first).exists())

    def test_bad_archive_or_member(self) -> None:
        """归档损坏或第二个成员校验失败都不能落地首个文件。"""
        self.files[self.second] = "0" * 64
        self.write_manifest()
        with self.assertRaisesRegex(ValueError, "解压后"):
            restore(self.root)
        self.archive.write_bytes(b"bad zip")
        with self.assertRaisesRegex(ValueError, "原包"):
            restore(self.root)
        self.assertFalse(self.engine.exists())

    def test_unsafe_paths(self) -> None:
        """即使清单被误改也限制写入范围。"""
        for name in (
            "run.py",
            "partition/detector/models/x.py",
            "/rig/node_modules/x",
            "rig/node_modules/../run.py",
            "rig/node_modules/CON.txt",
            "rig/node_modules/a:stream",
            "ue/VRM4U/a\\b",
            "ue/VRM4U/a./test",
        ):
            with self.subTest(name=name):
                self.assertFalse(allowed(name))
        self.files["rig/node_modules/../../unsafe"] = "0" * 64
        self.write_manifest()
        with self.assertRaises(ValueError):
            restore(self.root)
        self.assertFalse(self.engine.exists())

    def test_directory_link(self) -> None:
        """拒绝经符号链接或 Windows 目录联接写入外部目录。"""
        target = self.root.parent / "elsewhere"
        target.mkdir()
        self.engine.mkdir()
        link = self.engine / "rig"
        if os.name == "nt":
            # Windows 非管理员也能在本地 NTFS 临时目录创建目录联接。
            from _winapi import CreateJunction

            CreateJunction(str(target), str(link))
        else:
            link.symlink_to(target, target_is_directory=True)
        with self.assertRaises(ValueError):
            restore(self.root)
        self.assertEqual(list(target.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
