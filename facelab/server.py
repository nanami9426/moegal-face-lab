"""统一的本地 stdio 服务。无需为每个角色各开一个服务。"""

import asyncio
from typing import Any, Literal

from mcp.server.fastmcp import FastMCP, Image

from . import api
from .config import Settings
from .stages import TITLES

Target = Literal[
    "full",
    "preflight",
    "partition",
    "texture",
    "fit",
    "rig",
    "drive",
    "chin",
    "normals",
    "glb",
    "fbx",
    "ue",
    "blend",
    "verify",
    "contact",
    "motion",
]
View = Literal["front", "profile", "eyes_half", "wink", "smile_talk", "compare"]
SHOTS = {
    "regions": ("partition", "partition/regions.png"),
    "points": ("partition", "partition/keypoints.png"),
    "texture": ("texture", "texture/views/front.png"),
    "neutral": ("ue", "export/AoiLab/Saved/Proof/MToon_Neutral.png"),
    "blink": ("ue", "export/AoiLab/Saved/Proof/MToon_Blink.png"),
    "neck": ("ue", "export/AoiLab/Saved/Proof/MToon_Low.png"),
}


def service(cfg: Settings) -> FastMCP:
    """构建绑定配置的 MCP 服务。工具只能引用已注册角色和已有作业。

    Args:
        cfg: 启动时加载的本地配置。

    Returns:
        通过 stdio 启动的 FastMCP 服务。
    """
    app = FastMCP(
        "FaceLab",
        instructions=(
            "先 face_catalog。完整生产只需 face_build(character=角色ID)，保存 job_id，"
            "按 next 调 face_status。不要重复提交。review 表示完成但要复查，"
            "failed 时读取 log 和 next。已有任务用 face_step 补齐目标。"
        ),
    )

    @app.tool()
    def face_catalog() -> dict[str, Any]:
        """第一步，列出可用角色、环境、模块名称及预览选项。"""
        return api.catalog(cfg)

    @app.tool()
    def face_build(
        character: str,
        target: Target = "full",
        driver: Literal["morph", "material"] = "morph",
        chin: float | None = None,
        qa: bool = True,
        strength: float = 1.0,
    ) -> dict[str, Any]:
        """新建后台任务。默认 真实口腔、38 键、GLB、FBX、UE、Blender 和检测。

        Args:
            character: face_catalog 返回的角色 ID。
            target: 只看分区用 partition，只要角色模型用 glb，完整用 full。
            driver: 默认 morph，只有明确要求材质驱动时用 material。
            chin: 0 到 1，省略时使用角色配置。
            qa: 进入 UE 时是否自动检查 52 帧。
            strength: 眼周法线修正量，大于 0 且不超过 1。
        """
        return api.build(cfg, character, target, driver, chin, strength, qa, background=True)

    @app.tool()
    async def face_status(job_id: str, wait: int = 0) -> dict[str, Any]:
        """查询进度、产物与下一步。wait 可填 0 到 30 秒，等待完成时建议填 20。"""
        return await asyncio.to_thread(api.status, cfg, job_id, wait)

    @app.tool()
    def face_step(job_id: str, module: Target, single: bool = False) -> dict[str, Any]:
        """继续已有作业，自动补齐前置模块并复用已验证结果。

        Args:
            job_id: 先前任务的标识。
            module: 例如 texture、glb、full、contact、motion。
            single: 设为 true 时严格只运行指定模块，缺前置结果则返回提示。
        """
        return api.extend(cfg, job_id, module, single=single, background=True)

    @app.tool()
    def face_image(
        job_id: str,
        view: Literal["regions", "points", "texture", "neutral", "blink", "neck"] = "regions",
    ) -> Image:
        """直接返回已生成的检查图。regions 看分区，neck 看仰视，后三种要求 UE 验证。"""
        module, relative = SHOTS[view]
        job = cfg.job(job_id)
        file = (job / relative).resolve()
        if (
            not file.is_relative_to(job)
            or module not in api.status(cfg, job_id)["completed"]
            or not file.is_file()
        ):
            raise ValueError(f"需要先完成 {TITLES[module]} 并确认已生成所选视图")
        return Image(path=file)

    @app.tool()
    async def face_preview(
        job_id: str,
        preset: View = "front",
        options: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """在该作业的 UE 工程内实拍并返回图片路径。默认 MToon，compare 比较两种着色。

        Args:
            job_id: 已构建 UE 工程的任务。
            preset: front 正面，profile 侧脸，eyes_half 半闭，smile_talk 微笑发音，wink 单眨。
            options: 可省略。支持 yaw、span、blink_r、blink_l、voice、mood、follow 等姿势参数。
        """
        return await api.render(cfg, job_id, preset, options)

    @app.tool()
    async def face_compare_baseline(job_id: str) -> dict[str, Any]:
        """将 char01 或 char02 的已验证 UE 作业与锁定的当前基线逐项比较，检查 passed。"""
        return await asyncio.to_thread(api.regression, cfg, job_id)

    return app
