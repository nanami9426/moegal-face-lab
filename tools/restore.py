"""从运行时包恢复 Git 未跟踪的运行时，或只核验现有文件。"""

import argparse
import hashlib
import json
import os
import re
import shutil
import stat
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DIRECTORIES = (
    "rig/node_modules/",
    "texture/render/package/",
    "ue/VRM4U/",
    "ue/Template/Binaries/",
    "ue/Template/Plugins/AoiFace/Binaries/",
)
MODELS = "partition/detector/models/"


def sha256(path: Path) -> str:
    """以分块读取方式计算文件 SHA-256。"""
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def allowed(name: str) -> bool:
    """仅允许六处依赖，排除绝对路径、父目录、Windows 别名和数据流。"""
    if not name.startswith(DIRECTORIES) and not re.fullmatch(MODELS + r"[^/]+\.onnx", name):
        return False
    return all(
        re.fullmatch(r"[a-zA-Z0-9_.-]+", part)
        and not part.endswith(".")
        and not re.fullmatch(r"CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9]", part.split(".")[0], re.I)
        for part in name.split("/")
    )


def destination(engine: Path, name: str) -> Path:
    """逐级拒绝符号链接和 Windows 目录联接，避免写入其他位置。"""
    path = engine / name
    for current in (path, *path.parents):
        if current.is_symlink() or current.is_junction():
            raise ValueError(f"拒绝通过链接读写依赖 {current}")
        if current == engine:
            break
        if current != path and current.exists() and not current.is_dir():
            raise ValueError(f"父路径已被占用 {current}")
    return path


def restore(root: Path, archive: Path | None = None, *, check: bool = False) -> tuple[int, int]:
    """根据仓库清单核验本机文件，并按需补齐全部缺失依赖。

    Args:
        root: 仓库根目录。
        archive: 指定运行时压缩包，未指定时只在缺文件且需要恢复时寻找默认包。
        check: 为真时只读，显式提供的压缩包也会核验。

    Returns:
        清单文件总数及本次补齐的文件数。

    Raises:
        ValueError: 清单、路径、压缩包或已有文件不符合预期。
        OSError: 无法读取文件或创建新文件。
    """
    root = root.resolve()
    engine = root / "engine"
    data = json.loads((root / "tools/runtime.json").read_text(encoding="utf-8"))
    files: dict[str, str] = data["files"]
    if not files or len({key.casefold() for key in files}) != len(files):
        raise ValueError("运行时清单为空或路径重复")
    missing: list[str] = []
    conflicts: list[str] = []
    for name, digest in files.items():
        if not allowed(name) or not re.fullmatch("[0-9a-f]{64}", digest):
            raise ValueError(f"清单条目无效 {name}")
        path = destination(engine, name)
        if not path.exists():
            missing.append(name)
        elif not path.is_file() or sha256(path) != digest:
            conflicts.append(name)
    if conflicts:
        raise ValueError(
            f"{len(conflicts)} 个本地文件与清单不同，已保留。请先备份并移走 {conflicts[:5]}"
        )
    if check and missing:
        raise ValueError(f"缺少 {len(missing)} 个文件，例如 {missing[:3]}")
    if not missing and archive is None:
        return len(files), 0

    archive = archive or root.parent / "FaceLabData/Runtime.zip"
    with archive.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != data["sha256"]:
            raise ValueError(f"原包 SHA-256 与清单不符 {archive}")
        if not missing:
            return len(files), 0
        stream.seek(0)
        # 先验证全部缺件的新副本，再提交到 engine。绝不解压归档里的源码。
        with zipfile.ZipFile(stream) as package, tempfile.TemporaryDirectory(dir=root) as tmp:
            for i, name in enumerate(missing):
                info = package.getinfo("FaceLab/" + name)
                if info.is_dir() or stat.S_ISLNK(info.external_attr >> 16):
                    raise ValueError(f"压缩包成员不是普通文件 {name}")
                staged = Path(tmp) / str(i)
                with package.open(info) as src, staged.open("xb") as dst:
                    shutil.copyfileobj(src, dst)
                if sha256(staged) != files[name]:
                    raise ValueError(f"解压后 SHA-256 不符 {name}")
            for i, name in enumerate(missing):
                path = destination(engine, name)
                path.parent.mkdir(parents=True, exist_ok=True)
                # Windows 上 rename、POSIX 上 link 都会在目标被其他进程创建时失败。
                if os.name == "nt":
                    os.rename(Path(tmp) / str(i), path)
                else:
                    os.link(Path(tmp) / str(i), path)
    return len(files), len(missing)


def main() -> int:
    """执行命令，完整返回 0，缺件、校验失败或无法恢复返回 1。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, help="运行时包 Runtime.zip 的位置")
    parser.add_argument("--check", action="store_true", help="只检查本地文件，不恢复")
    args = parser.parse_args()
    try:
        total, added = restore(ROOT, args.archive, check=args.check)
    except (OSError, ValueError, KeyError, zipfile.BadZipFile) as exc:
        print(f"运行时检查失败。{exc}", file=sys.stderr)
        return 1
    print(f"运行时完整，已核验 {total} 个文件，新增 {added} 个。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
