"""集中解析可移动的本地配置及作业标识。"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
ENGINE = ROOT / "engine"
DEFAULT = ROOT / "config" / "characters.json"


def read(file: Path) -> dict[str, Any]:
    return json.loads(file.read_text("utf-8-sig"))


def save(file: Path, value: dict[str, Any]) -> None:
    """原子替换 JSON，避免后台更新时客户端读到半截文件。"""
    temp = file.with_suffix(f".{uuid.uuid4().hex}.tmp")
    temp.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False), "utf8")
    temp.replace(file)


def sha(file: Path) -> str:
    with file.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def fraction(value: float, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} 应为 0 至 1 之间的数值")
    if not math.isfinite(value) or not 0 <= value <= 1:
        raise ValueError(f"{name} 超出 0 至 1 的范围")
    return float(value)


@dataclass(frozen=True)
class Character:
    """本地注册的单个角色。

    Args:
        name: 展示名。
        source: 原始高模文件。
        front: 可选正面原画。
        chin: 默认下巴修正强度。
    """

    name: str
    source: Path
    front: Path | None
    chin: float


@dataclass(frozen=True)
class Settings:
    """配置文件中的相对路径一律以配置文件所在目录为起点。

    Args:
        file: 当前配置文件。
        runs: 生成的作业目录。
        evidence: 基线检查图压缩包。
        blender: Blender 可执行文件。
        ue: Unreal Engine 根目录。
        characters: 允许工具处理的角色。
    """

    file: Path
    runs: Path
    evidence: Path
    blender: Path
    ue: Path
    characters: dict[str, Character]

    def job(self, token: str) -> Path:
        if not re.fullmatch(r"[0-9a-f]{16}", token):
            raise ValueError("无效的 job_id，请使用构建返回的 16 位标识")
        path = (self.runs / token).resolve()
        if path.parent != self.runs:
            raise ValueError("作业路径超出配置的目录")
        return path


def load(path: str | Path | None = None) -> Settings:
    """加载服务端配置，工具调用本身不能改变可执行文件或输入根目录。

    Args:
        path: 显式配置，优先于 FACELAB_CONFIG 与仓库默认配置。

    Returns:
        包含已解析路径与全部注册角色的只读配置对象。
    """
    p = Path(path or os.getenv("FACELAB_CONFIG") or DEFAULT).resolve(strict=True)
    data = read(p)

    def resolve(value: str) -> Path:
        return (p.parent / value).resolve()

    characters = {}
    for key, row in data["characters"].items():
        if not re.fullmatch(r"[a-zA-Z0-9_-]{1,48}", key):
            raise ValueError("角色 ID 只能使用英文、数字、连字符或下划线")
        characters[key] = Character(
            row.get("name", key),
            resolve(row["input"]),
            resolve(row["front"]) if row.get("front") else None,
            fraction(row.get("chin", 0), "chin"),
        )
    return Settings(
        p,
        resolve(data["runs"]),
        resolve(data["evidence"]),
        resolve(os.getenv("BLENDER_EXE") or data["blender"]),
        resolve(os.getenv("UE_ROOT") or data["ue"]),
        characters,
    )
