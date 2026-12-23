"""构建任务。每次新建独立目录，已验证步骤可供下一次扩展。"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import time
import uuid
from pathlib import Path
from typing import Any

from .config import ROOT, Settings, fraction, read, save, sha
from .stages import TITLES, commands, dependencies, outputs, plan

HIDDEN = getattr(subprocess, "CREATE_NO_WINDOW", 0)
Record = dict[str, Any]


def create(
    cfg: Settings,
    character: str,
    driver: str = "morph",
    chin: float | None = None,
    strength: float = 1.0,
    qa: bool = True,
) -> str:
    """创建只绑定一个角色及一组参数的构建任务。

    Args:
        cfg: 主机配置。
        character: 注册角色 ID。
        driver: 表情驱动方式。
        chin: 下巴修正量，缺省使用角色配置。
        strength: 眼周法线修正量。
        qa: 是否在 UE 阶段检查运行时。

    Returns:
        独立作业标识。
    """
    if character not in cfg.characters:
        raise ValueError("未知角色，请先从列表选择 " + ", ".join(cfg.characters))
    char = cfg.characters[character]
    chin = char.chin if chin is None else fraction(chin, "chin")
    dependencies(driver, chin)
    if not fraction(strength, "strength"):
        raise ValueError("法线强度应大于零")
    if not char.source.is_file() or char.source.suffix.lower() != ".glb":
        raise ValueError(f"找不到 GLB，请检查角色配置 {char.source}")
    if char.front and not char.front.is_file():
        raise ValueError(f"缺少正面图 {char.front}，请检查配置或移除 front")
    token = uuid.uuid4().hex[:16]
    job = cfg.job(token)
    (job / "logs").mkdir(parents=True)
    req = dict(
        job_id=token,
        character=character,
        driver=driver,
        chin=chin,
        strength=strength,
        qa=qa,
        input=str(char.source),
        input_sha256=sha(char.source),
        front=str(char.front) if char.front else None,
        front_sha256=sha(char.front) if char.front else None,
    )
    save(job / "request.json", req)
    save(
        job / "summary.json",
        dict(
            **req,
            state="new",
            reference=False,
            chin_strength=chin,
            steps=[],
            completed=[],
            review=[],
            files={},
            digests={},
        ),
    )
    return token


def validate(cfg: Settings, job: Path, req: Record, state: Record) -> None:
    """续跑前验证原件及已交付的中间文件，避免引用失效或混用。"""
    if job.name != req["job_id"] or any(state.get(k) != v for k, v in req.items()):
        raise ValueError("任务参数与记录不匹配，请新建作业")
    char = cfg.characters[req["character"]]
    for key, ref in (("input", char.source), ("front", char.front)):
        if (str(ref) if ref else None) != req[key] or (ref and sha(ref) != req[key + "_sha256"]):
            raise ValueError(f"源文件 {key} 已变化，请重新构建")
    for item, digest in state["digests"].items():
        if sha(job / item) != digest:
            raise ValueError(f"步骤文件已变化，请重新构建 {item}")


def _execute(cfg: Settings, job: Path, req: Record, name: str) -> None:
    env = dict(
        os.environ, BLENDER_EXE=str(cfg.blender), PYTHONDONTWRITEBYTECODE="1", PYTHONUTF8="1"
    )
    env.pop("FACE_DRAWING", None)
    if req["front"]:
        env["FACE_DRAWING"] = req["front"]
    if name == "verify":
        (job / "qa").mkdir(exist_ok=True)
    with (job / "logs" / f"{name}.log").open("ab") as log:
        for args in commands(name, cfg, job, req):
            cmd = args if name == "blend" else [sys.executable, "-B", "-X", "utf8", *args]
            proc = subprocess.run(
                cmd,
                cwd=ROOT,
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=subprocess.STDOUT,
                creationflags=HIDDEN,
                check=False,
            )
            if proc.returncode:
                raise RuntimeError(f"{TITLES[name]}失败，查看 {log.name}")


def _collect(job: Path, req: Record, state: Record, name: str) -> None:
    """仅在产物存在且能读回时把步骤标为完成。"""
    paths = outputs(name, req)
    for item in paths:
        file = job / item
        if not file.is_file() or not file.stat().st_size:
            raise FileNotFoundError(f"步骤缺少预期文件 {item}")
        state["digests"][item] = sha(file)
    # 主输出以外的分区数据、贴图层和材质代码也是下一阶段的输入。
    extra = {
        "partition": ["partition/*.json", "partition/*.npz", "partition/*.png"],
        "texture": ["texture/layers/*", "texture/*.png", "texture/parameters.json"],
        "drive": ["drive/ueinputs/*"],
    }
    for pattern in extra.get(name, []):
        for file in job.glob(pattern):
            key = file.relative_to(job).as_posix()
            if file.is_file() and key not in state["digests"]:
                state["digests"][key] = sha(file)
    state["files"][name] = [str(job / item) for item in paths]
    if name == "preflight":
        state["repaired_normals"] = len(read(job / "ready/preflight.json")["repairs"])
    if name in ("partition", "texture"):
        state["review"].extend(read(job / name / "result.json")["review"])
    if name in ("glb", "fbx", "ue"):
        export = read(job / "export/run.json")
        for key in (
            "neutral_sha256",
            "glb_sha256",
            "shape_count",
            "shape_names",
            "runtime_channels",
            "fbx_shape_count",
            "ue_shape_count",
            "runtime_verified",
            "runtime_bindings",
            "checked_frames",
            "manual",
            "correctives",
        ):
            if key in export:
                state[key] = export[key]
    state["completed"].append(name)


def execute(cfg: Settings, token: str) -> None:
    """执行已占用的任务，作业进度可从另一进程查询。

    Args:
        cfg: 带注册源文件的服务端配置。
        token: 由 submit 创建并锁定的作业标识。
    """
    job = cfg.job(token)
    state = read(job / "summary.json")
    req = read(job / "request.json")
    current = ""
    try:
        state.update(state="running", pid=os.getpid())
        save(job / "summary.json", state)
        validate(cfg, job, req, state)
        for current in state["pending"]:
            state["active"] = current
            save(job / "summary.json", state)
            start = time.monotonic()
            _execute(cfg, job, req, current)
            _collect(job, req, state, current)
            state["steps"].append(
                dict(name=current, code=0, seconds=round(time.monotonic() - start, 3))
            )
            save(job / "summary.json", state)
        validate(cfg, job, req, state)
        state.update(state="review" if state["review"] else "ok", active=None, pending=[])
    except Exception as exc:
        state.update(state="failed", error=str(exc), failed_module=current)
        if current:
            state["log"] = str(job / "logs" / f"{current}.log")
        raise
    finally:
        save(job / "summary.json", state)
        (job / ".busy").unlink(missing_ok=True)


def submit(
    cfg: Settings,
    token: str,
    target: str = "full",
    *,
    single: bool = False,
    background: bool = False,
) -> None:
    """扩展同一任务，已完成步骤只检查，不覆盖。

    Args:
        cfg: 本机配置。
        token: 现有任务 ID。
        target: 单一模块或 full。
        single: 仅执行指定模块，前置产物缺失时给出提示。
        background: 在独立 Python 进程中执行，供 MCP 快速返回。
    """
    job = cfg.job(token)
    lock = job / ".busy"
    try:
        lock.touch(exist_ok=False)
    except FileExistsError:
        raise RuntimeError("作业正在执行，请先查询进度") from None
    launched = False
    try:
        state = read(job / "summary.json")
        if state["state"] == "failed":
            raise ValueError("请保留失败日志并新建作业，避免使用不完整文件")
        req = read(job / "request.json")
        todo = [s for s in plan(target, req["driver"], req["chin"]) if s not in state["completed"]]
        if single and (target == "full" or any(s != target for s in todo)):
            raise ValueError(f"单步缺少前置模块 {todo}，请用自动补齐模式")
        if not todo:
            validate(cfg, job, req, state)
            return
        if "rig" in todo and not shutil.which("node"):
            raise FileNotFoundError("身体减面需要 Node.js")
        if set(todo) & {"texture", "fbx", "blend", "ue"} and not cfg.blender.is_file():
            raise FileNotFoundError("检查 BLENDER_EXE 或配置中的 blender")
        if (
            set(todo) & {"ue", "motion"}
            and not (cfg.ue / "Engine/Binaries/Win64/UnrealEditor-Cmd.exe").is_file()
        ):
            raise FileNotFoundError("检查 UE_ROOT，或选择 glb 目标")
        # target 表示实际导出层级，requested 表示本次请求，供回归程序与 Agent 分别读取。
        state.update(requested=target, pending=todo, state="queued", active=None)
        state["target"] = "ue" if "ue" in todo + state["completed"] else target
        save(job / "summary.json", state)
        if background:
            cmd = [sys.executable, "-B", "-X", "utf8", "-m", "facelab.worker", str(cfg.file), token]
            try:
                with (job / "worker.log").open("ab") as stream:
                    subprocess.Popen(
                        cmd,
                        cwd=ROOT,
                        stdin=subprocess.DEVNULL,
                        stdout=stream,
                        stderr=subprocess.STDOUT,
                        creationflags=HIDDEN,
                    )
            except OSError as error:
                state.update(state="failed", error=str(error))
                save(job / "summary.json", state)
                raise
            launched = True
        else:
            launched = True
            execute(cfg, token)
    finally:
        if not launched:
            lock.unlink(missing_ok=True)
