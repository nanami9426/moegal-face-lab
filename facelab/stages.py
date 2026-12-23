"""所有入口共用的阶段依赖图和执行命令。"""

from pathlib import Path
from typing import Any

from .config import ENGINE, Settings

TITLES = {
    "preflight": "检查 GLB 和修复坏法线",
    "partition": "识别五官并生成 UV 分区",
    "texture": "生成分层贴图和遮挡检查",
    "fit": "从原始模型计算骨骼与权重",
    "rig": "保留面部并简化身体、附加蒙皮",
    "drive": "生成眼嘴标定、图集与相机参数",
    "chin": "局部修正下巴并检查边界",
    "normals": "校正眼周法线",
    "glb": "生成游戏 GLB，默认含真实口腔和形态键",
    "fbx": "转换 FBX 并回读",
    "ue": "构建 UE 工程，可选执行 52 帧验证",
    "blend": "生成可编辑 Blender 工程并重读",
    "verify": "检查局部网格、连续眨眼和口周侧脸",
    "contact": "检查牙舌、舌根和可见暗带",
    "motion": "录制 UE MToon 的 240 帧混合动作",
    "full": "完整构建到 UE，形态键路线附带 Blender 和几何复核",
}

ARTIFACTS = {
    "preflight": ["ready/preflight.json", "ready/Source.glb"],
    "partition": ["partition/regions.png", "partition/keypoints.png", "partition/result.json"],
    "texture": [
        "texture/Aoi.glb",
        "texture/Face.png",
        "texture/views/front.png",
        "texture/result.json",
    ],
    "fit": ["rig/skin/fit.json", "rig/skin/skin.npz", "rig/skin/skeleton.json"],
    "rig": ["rig/Aoi.glb", "rig/mesh.json"],
    "drive": [
        "drive/ueinputs/eyes.json",
        "drive/ueinputs/portrait.ini",
        "drive/ueinputs/T_Eyes.png",
    ],
    "chin": ["chin/Aoi.glb", "chin/qa.json"],
    "glb": ["export/game/Aoi.glb"],
    "fbx": ["export/ue/Aoi.fbx", "export/ue/ue.json"],
    "ue": ["export/AoiLab/AoiLab.uproject", "export/AoiLab/Play-MToon.cmd"],
    "blend": ["editable/Editable.blend", "editable/validation.json"],
    "verify": ["qa/mixing.json", "qa/shape_qa.json", "qa/profile/profile.json"],
    "contact": ["contact/contact.json", "contact/contact.csv"],
    "motion": ["motion/trace.json"],
}


def dependencies(driver: str, chin: float) -> dict[str, list[str]]:
    """计算每个模块的直接输入，保留骨架拟合与面部贴图的独立分支。

    Args:
        driver: morph 或 material。
        chin: 下巴修正量，零表示跳过。

    Returns:
        当前配置可以运行的模块及它们的前置模块。
    """
    if driver not in ("material", "morph"):
        raise ValueError("driver 只支持 morph 或 material")
    deps = {
        "preflight": [],
        "partition": ["preflight"],
        "texture": ["partition"],
        "fit": ["preflight"],
        "rig": ["texture", "fit"],
        "drive": ["texture"],
        "normals": ["rig", "drive"] + (["chin"] if chin else []),
        "glb": ["normals"],
        "fbx": ["glb"],
        "ue": ["fbx"],
        "full": ["ue"],
    }
    if chin:
        deps["chin"] = ["rig"]
    if driver == "morph":
        deps.update(blend=["glb"], verify=["glb"], contact=["glb"], motion=["ue"])
        deps["full"].extend(["blend", "verify"])
    return deps


def plan(target: str, driver: str, chin: float) -> list[str]:
    """按依赖顺序展开目标，full 是组合任务。"""
    deps = dependencies(driver, chin)
    if target not in deps:
        if target == "chin":
            raise ValueError("当前 chin 为零，如需修正请在新建作业时设置 chin=1")
        raise ValueError(f"当前 {driver} 不支持该目标。可选值为 {', '.join(deps)}")
    result: list[str] = []

    def visit(name: str) -> None:
        if name not in result:
            for parent in deps[name]:
                visit(parent)
            if name != "full":
                result.append(name)

    visit(target)
    return result


def outputs(name: str, req: dict[str, Any]) -> list[str]:
    if name == "normals":
        folder = "neutral" if req["driver"] == "morph" else "game"
        return [f"export/{folder}/Aoi.glb", f"export/{folder}/normals.json"]
    paths = list(ARTIFACTS[name])
    if name == "glb" and req["driver"] == "morph":
        paths += ["export/game/shapes.json", "export/game/AutoFace.png"]
    if name == "ue" and req["qa"]:
        paths.append("export/AoiLab/Saved/Proof/MToon_Neutral.png")
    return paths


def commands(
    name: str,
    cfg: Settings,
    job: Path,
    req: dict[str, Any],
) -> list[list[str]]:
    """生成参数数组。执行器直接调用固定脚本，所有输入路径作为独立参数。

    Args:
        name: 已经过依赖检查的阶段。
        cfg: 当前主机环境。
        job: 单次作业目录。
        req: 初次提交时冻结的构建参数。

    Returns:
        模块的命令列表，默认由当前 Python 解释器运行。
    """
    ready, tex, part = job / "ready", job / "texture", job / "partition"
    source, rig = ready / "Source.glb", job / "rig"
    original = Path(req["input"])
    drive, exp = job / "drive", job / "export"
    maps = drive / "ueinputs"
    skinned = rig / "Aoi.glb"
    game = exp / "game" / "Aoi.glb"
    neutral = exp / "neutral" / "Aoi.glb"
    jaw = job / "chin" / "Aoi.glb"
    qa = job / "qa"

    def call(script: str, *args: object) -> list[str]:
        return [str(ENGINE / script), *map(str, args)]

    if name in ("normals", "glb", "fbx", "ue"):
        args = call(
            "ue/pipeline.py",
            "--stage",
            name,
            "--input",
            jaw if req["chin"] else skinned,
            "--maps",
            maps,
            "--texture",
            tex,
            "--out",
            exp,
            "--driver",
            req["driver"],
            "--strength",
            req["strength"],
            "--blender",
            cfg.blender,
            "--engine",
            cfg.ue,
        )
        if name != "normals":
            args.extend(["--after", {"glb": "normals", "fbx": "glb", "ue": "fbx"}[name]])
        if name == "ue" and req["qa"]:
            args.append("--qa")
        return [args]
    if name == "blend":
        return [
            [
                str(cfg.blender),
                "--background",
                "--factory-startup",
                "--disable-autoexec",
                "-t",
                "6",
                "--python-exit-code",
                "1",
                "-P",
                str(ENGINE / "editable" / script),
                "--",
                "--input",
                str(game),
                "--out",
                str(job / "editable"),
            ]
            for script in ("make.py", "reopen.py")
        ]
    return {
        "preflight": [call("preflight.py", "--input", original, "--out", ready)],
        "partition": [call("partition/run.py", "--input", source, "--out", part)],
        "texture": [call("texture/run.py", "--input", source, "--partition", part, "--out", tex)],
        "fit": [call("rig/fit.py", "--input", original, "--out", rig / "skin")],
        "rig": [
            call("rig/game.py", "--src", tex / "Aoi.glb", "--skin", rig / "skin", "--out", rig)
        ],
        "drive": [
            call("drive/drive.py", "--texture", tex, "--out", drive),
            call("frame.py", part, ready, maps),
        ],
        "chin": [
            call("chin.py", "--input", skinned, "--out", jaw.parent, "--strength", req["chin"]),
            call(
                "chin_check.py",
                "--before",
                skinned,
                "--after",
                jaw,
                "--out",
                jaw.parent / "qa.json",
            ),
        ],
        "verify": [
            call("verify_mix.py", "--folder", game.parent, "--out", qa / "mixing.json"),
            call("qa/inspect_shapes.py", "--input", game, "--out", qa),
            call(
                "profile/profile_qa.py",
                "--neutral",
                neutral,
                "--after",
                game,
                "--out",
                qa / "profile",
            ),
        ],
        "contact": [
            call(
                "contact/contact.py",
                "--input",
                game,
                "--out",
                job / "contact",
                "--steps",
                10,
                "--size",
                768,
            )
        ],
        "motion": [
            call(
                "ue/mix_clip.py",
                "--app",
                exp / "AoiLab",
                "--engine",
                cfg.ue,
                "--out",
                job / "motion",
            )
        ],
    }[name]
