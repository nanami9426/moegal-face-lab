"""给命令行和 MCP 共用的简短结果。完整证据保存在每次作业目录。"""

from __future__ import annotations

import shutil
import sys
import time
from pathlib import Path
from typing import Any

from .config import ENGINE, ROOT, Settings, read, save
from .jobs import Record, create, submit
from .preview import PRESETS, preview

# Windows 下必须在 stdio 读线程启动前导入 NumPy，避免首次回归在管道读取时卡住。
from .regression import compare
from .stages import TITLES, dependencies, plan

REVIEWS = {
    "brow_R_fringe_occlusion": "刘海挡住角色右眉",
    "brow_L_fringe_occlusion": "刘海挡住角色左眉",
    "mouth_thin_on_uv0": "全身 UV 上嘴线较细，请看独立脸图",
    "brow_area_asymmetry": "左右眉检测面积有差异",
    "inspect_occluded_eyebrow_ends": "检查被遮挡的眉尾",
    "check_oblique_inner_lids": "斜看内眼角是否正常",
    "detected_brow_lengths_asymmetric": "检查眉长是否协调",
    "brow_L_weak_line": "左侧眉线信号较弱",
    "brow_R_weak_line": "右侧眉线信号较弱",
    "dark_neck_line": "从低角度检查脖子暗线",
    "low_neck_skin_support": "脖子可见皮肤样本偏少",
    "weak_landmark_support": "五官关键点不稳定",
    "review_iris_centers": "检查两侧虹膜中心",
}

HINTS = {
    "preflight": "检查未绑定、单网格单图元、内嵌贴图和 32 位三角索引。",
    "partition": "先检查正面朝向和遮挡，确认已恢复 ONNX 模型。",
    "texture": "检查 Blender 路径及正面图是否居中、双眼睁开。",
    "fit": "请确认双臂垂下且与身体分离，检查腿部和裙摆是否粘连。",
    "rig": "检查 Node.js 以及 engine/rig/node_modules。",
    "ue": "检查 UE 引擎版本和 export/logs，先看最近失败的阶段。",
    "motion": "检查运行日志和磁盘空间，不要覆盖之前录制的帧。",
}


def _exited(pid: int) -> bool:
    """判断 Windows 工作进程是否已退出，权限不足时不推断失败。"""
    if sys.platform != "win32":
        return False
    import win32api
    import win32con
    import win32event

    try:
        handle = win32api.OpenProcess(win32con.SYNCHRONIZE, False, pid)
    except win32api.error as exc:
        return exc.winerror == 87  # ERROR_INVALID_PARAMETER 对应不存在的进程。
    try:
        return win32event.WaitForSingleObject(handle, 0) == win32event.WAIT_OBJECT_0
    finally:
        handle.Close()


def _progress(meta: Path) -> Record:
    """在查询时报告意外中断，保留磁盘记录和锁供排查。"""
    state = read(meta)
    if state["state"] == "running" and state.get("pid") and _exited(state["pid"]):
        # 进程可能恰好在查询时正常收尾。重读以获得最后一次原子提交。
        latest = read(meta)
        if latest["state"] == "running" and latest.get("pid") == state["pid"]:
            latest.update(state="failed", error="执行进程意外退出，原任务已保留，请新建作业。")
        return latest
    return state


def catalog(cfg: Settings) -> Record:
    """列出注册输入、常用目标和当前机器依赖，不启动 Blender 或 UE。"""
    files = {
        "detector": all(
            (ENGINE / "partition/detector/models" / f"{name}.onnx").is_file()
            for name in ("yolov3", "hrnetv2")
        ),
        "blender": cfg.blender.is_file(),
        "node": bool(shutil.which("node")),
        "meshoptimizer": (ENGINE / "rig/node_modules/meshoptimizer/package.json").is_file(),
        "ue": (cfg.ue / "Engine/Binaries/Win64/UnrealEditor-Cmd.exe").is_file(),
        "template": (ENGINE / "ue/Template/Binaries/Win64/UnrealEditor-AoiLab.dll").is_file(),
        "evidence": cfg.evidence.is_file(),
    }
    recent = []
    for file in sorted(
        cfg.runs.glob("*/summary.json"), key=lambda x: x.stat().st_mtime, reverse=True
    ):
        try:
            record = _progress(file)
            if record["character"] in cfg.characters and cfg.job(record["job_id"]) == file.parent:
                recent.append(
                    {k: record[k] for k in ("job_id", "character", "driver", "state", "completed")}
                )
        except (ValueError, OSError, KeyError, TypeError):
            continue
        if len(recent) == 6:
            break
    return dict(
        characters={
            k: dict(
                name=v.name,
                glb=v.source.is_file(),
                front=v.front.is_file() if v.front else None,
                chin=v.chin,
            )
            for k, v in cfg.characters.items()
        },
        available=files,
        modules=TITLES,
        previews=list(PRESETS),
        recent=recent,
        next="先用 face_build(character='角色ID')。只看分区时加 target='partition'。"
        "返回 job_id 后查询 face_status，不要重复新建。",
    )


def status(cfg: Settings, token: str, wait: int = 0) -> Record:
    """在限时内等待或立即返回进度、主要产物、复核清单和下一步。

    Args:
        cfg: 服务端配置。
        token: 作业标识。
        wait: 最多等待秒数，完成时立即返回。

    Returns:
        简短的结构化状态，详细信息由 summary 路径指向。
    """
    if not 0 <= wait <= 30:
        raise ValueError("等待时间须在 0 至 30 秒")
    job = cfg.job(token)
    meta = job / "summary.json"
    if not meta.is_file():
        raise ValueError("找不到该作业，请检查 job_id 和配置目录")
    deadline = time.monotonic() + wait
    while True:
        state = _progress(meta)
        busy = state["state"] in ("queued", "running")
        if not busy or time.monotonic() >= deadline:
            break
        time.sleep(0.35)
    done = state["completed"]
    phase = state.get("active")
    active = TITLES.get(phase, phase)
    ready = [
        s
        for s, need in dependencies(state["driver"], state["chin"]).items()
        if s != "full" and s not in done and set(need).issubset(done)
    ]
    info = dict(
        job_id=token,
        character=state["character"],
        driver=state["driver"],
        state=state["state"],
        active=active,
        completed=done,
        remaining=[s for s in state.get("pending", []) if s not in done],
        ready=[] if busy else ready,
        summary=str(meta),
        artifacts={k: v[0] for k, v in state["files"].items()},
        review=[REVIEWS.get(k, k) for k in state["review"]],
    )
    for key in ("shape_count", "ue_shape_count", "runtime_verified", "checked_frames"):
        if key in state:
            info[key] = state[key]
    if busy:
        info.update(next=f"face_status(job_id='{token}', wait=20)")
    elif state["state"] == "failed":
        module = state.get("failed_module")
        info.update(
            error=state.get("error"),
            log=state.get("log", str(job / "worker.log")),
            ready=[],
            next=HINTS.get(module, "检查日志，修复输入或配置后新建作业。"),
        )
    elif "ue" in done:
        info.update(next=f"face_preview(job_id='{token}', preset='smile_talk')，并检查复核清单。")
    else:
        info.update(next=f"如需完整资产，调用 face_step(job_id='{token}', module='full')。")
    return info


def build(
    cfg: Settings,
    character: str,
    target: str = "full",
    driver: str = "morph",
    chin: float | None = None,
    strength: float = 1.0,
    qa: bool = True,
    *,
    background: bool = False,
) -> Record:
    """冻结输入并创建一份作业，按需执行目标的所有前置模块。

    Args:
        cfg: 注册配置。
        character: 角色 ID。
        target: 处理阶段，full 包含 UE 和形态键复核。
        driver: morph 或 material。
        chin: 下巴修正量。
        strength: 眼周法线修正量。
        qa: UE 构建是否启动运行验证。
        background: 后台执行并立即返回。

    Returns:
        可用于继续执行的作业状态。
    """
    if character in cfg.characters:
        plan(target, driver, cfg.characters[character].chin if chin is None else chin)
    token = create(cfg, character, driver, chin, strength, qa)
    return extend(cfg, token, target, background=background)


def extend(
    cfg: Settings,
    token: str,
    module: str,
    *,
    single: bool = False,
    background: bool = False,
) -> Record:
    try:
        submit(cfg, token, module, single=single, background=background)
    except Exception as error:
        if (cfg.job(token) / "summary.json").is_file():
            result = status(cfg, token)
            if result["state"] == "failed":
                return result
        raise ValueError(f"作业 {token} 未提交。{error}") from error
    return status(cfg, token)


def completed(cfg: Settings, token: str) -> Path:
    info = status(cfg, token)
    if info["state"] not in ("ok", "review") or "ue" not in info["completed"]:
        raise ValueError("请先等待 UE 作业结束，或用 face_step 补齐 ue")
    return cfg.job(token)


async def render(
    cfg: Settings,
    token: str,
    preset: str,
    options: dict[str, Any] | None = None,
) -> Record:
    job = completed(cfg, token)
    if (job / ".busy").exists():
        raise RuntimeError("作业尚未释放，请稍候再试")
    project = job / "export/AoiLab/AoiLab.uproject"
    return await preview(project, cfg.ue, job / "previews", preset, options)


def regression(cfg: Settings, token: str) -> Record:
    """按作业绑定的基线作比较，证据不足时拒绝将它判作通过。"""
    job = completed(cfg, token)
    state = read(job / "summary.json")
    if state["character"] not in ("char01", "char02") or not state.get("runtime_verified"):
        raise ValueError("基线回归只支持启用运行时验证的 char01、char02 形态键版")
    result = compare(state["character"], job, cfg.evidence)
    dest = job / "regression.json"
    save(dest, result)
    return dict(job_id=token, passed=result["passed"], checks=result["checks"], report=str(dest))


def mcp_config(cfg: Settings) -> Record:
    return {
        "mcpServers": {
            "facelab": {
                "command": str(Path(sys.executable).absolute()),
                "args": [
                    "-B",
                    "-X",
                    "utf8",
                    str(ROOT / "launch.py"),
                    "--config",
                    str(cfg.file),
                    "serve",
                ],
            }
        }
    }
