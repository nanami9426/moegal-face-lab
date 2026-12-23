"""复用 FaceLab 的 UE 预览实现，向 CLI 和 MCP 返回可序列化的截图记录。"""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

_FRONT = {"span": 23.0, "follow": False}
_SINGLE = {**_FRONT, "mode": "mtoon"}

PRESETS: dict[str, dict[str, Any]] = {
    "front": dict(_SINGLE),
    "profile": {**_SINGLE, "yaw": -90.0},
    "eyes_half": {**_SINGLE, "blink_r": 0.5, "blink_l": 0.5},
    "smile_talk": {**_SINGLE, "mood": "Joy", "voice": "A"},
    "wink": {**_SINGLE, "mood": "Wink"},
    "compare": dict(_FRONT),
}

# 与底层 stdio 服务相同，一个事件循环内的多个请求串行占用 UE。
_QUEUE = asyncio.Lock()


async def preview(
    project: Path,
    engine: Path,
    runs: Path,
    preset: str = "front",
    options: dict | None = None,
) -> dict:
    """在指定的本地工程中渲染单帧或同机位的双风格对照。

    Args:
        project: 已构建的 AoiLab.uproject 文件。
        engine: UE 安装根目录，包含 Engine 子目录。
        runs: 预览输出根目录，每次调用在其下创建唯一子目录。
        preset: PRESETS 中的预设名，默认为正面中性。
        options: 对预设的覆盖项，仅允许底层服务的姿态参数。compare 禁止设置 mode。

    Returns:
        JSON 可序列化的结果字典，preview 指向 PNG 文件。对照还提供 difference、
        metrics 和两个独立渲染记录 renders。返回值不包含缩略图或二进制数据。

    Raises:
        ValueError: 预设、参数或路径不合法。
        OSError: 所需工程、可执行文件或输出目录不可用。
        RuntimeError: UE 渲染、截图校验或对照生成失败。
    """
    if not isinstance(preset, str) or preset not in PRESETS:
        raise ValueError(f"Unknown preview preset. Choose from {', '.join(PRESETS)}")
    if options is not None and not isinstance(options, dict):
        raise ValueError("Preview options must be a JSON object")
    overrides = options if options is not None else {}
    if preset == "compare" and "mode" in overrides:
        raise ValueError("compare renders both custom and mtoon. Omit mode.")

    # 延迟载入仓库内的固定模块。绝不从用户提供的工程目录加载 Python 文件。
    from engine.ue.Template.MCP import server as ue

    params = ue.pose_values({**PRESETS[preset], **overrides})
    config = ue.Config(
        project=ue.absolute_local(Path(project).absolute()),
        engine=ue.absolute_local(Path(engine).absolute()),
        runs=ue.absolute_local(Path(runs).absolute()),
    )
    # render 和 compare 均会在启动前执行 Config.check，并核验每张 PNG。
    async with _QUEUE:
        render = ue.compare if preset == "compare" else ue.render
        _, result = await render(config, params)
    return result
