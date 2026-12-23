"""通过真实 stdio 客户端验证工具发现、后台作业和分步调用。"""

import argparse
import asyncio
import json
from pathlib import Path
from typing import Any

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

ROOT = Path(__file__).resolve().parents[1]


async def test(session: ClientSession, args: argparse.Namespace) -> None:
    """验证 MCP 接口，保留服务器返回的作业 ID 供追溯。

    Args:
        session: 已初始化的 stdio 会话。
        args: 测试角色与可选扩展目标，或要核对的既有作业。
    """
    names = {tool.name for tool in (await session.list_tools()).tools}
    required = {
        "face_catalog",
        "face_status",
        "face_build",
        "face_image",
        "face_step",
        "face_preview",
        "face_compare_baseline",
    }
    if not required <= names:
        raise RuntimeError(f"缺少工具 {required - names}")

    async def call(name: str, **data: Any) -> dict[str, Any]:
        res = await session.call_tool(name, data)
        if res.isError:
            raise RuntimeError(str(res.content[0])[:800])
        if name == "face_image":
            if res.content[0].type != "image" or not res.content[0].data:
                raise ValueError("没有收到分区图")
            return {}
        return res.structuredContent or json.loads(res.content[0].text)

    async def wait(token: str) -> dict[str, Any]:
        async with asyncio.timeout(1800):
            while True:
                s = await call("face_status", job_id=token, wait=15)
                print(token, s["state"], s["active"], flush=True)
                if s["state"] in {"review", "ok"}:
                    return s
                if s["state"] == "failed":
                    raise RuntimeError(s)

    catalog = await call("face_catalog")
    print("Registered", sorted(catalog["characters"]), "Tools", sorted(names), flush=True)
    if args.both:
        # 只传角色 ID，验证 Agent 用默认设置就能完成构建。
        keys = []
        for character in ("char01", "char02"):
            info = await call("face_build", character=character)
            print(character, info["job_id"], flush=True)
            keys.append(info["job_id"])
        args.job = keys
    if args.job:
        # 即使第一份对照有差异，也要等待所有作业结束再关闭客户端。
        failures = []
        for key in args.job:
            try:
                await wait(key)
            except RuntimeError as exc:
                failures.append(str(exc))
        if failures:
            raise RuntimeError(failures)
        for key in args.job:
            report = await call("face_compare_baseline", job_id=key)
            if not report["passed"]:
                failures.append((key, report["checks"]))
                continue
            pic = await call("face_preview", job_id=key, preset="smile_talk")
            print("PASS", key, pic["preview"], flush=True)
        if failures:
            raise ValueError(failures)
        return

    data = {"character": args.character, "driver": args.driver, "target": "partition"}
    result = await call("face_build", **data)
    key = result["job_id"]
    print("NEW", key, flush=True)
    first = await wait(key)
    await call("face_image", job_id=key, view="regions")
    print("PNG OK", flush=True)
    if args.extend:
        await call("face_step", job_id=key, module="texture", single=True)
        await wait(key)
        await call("face_step", job_id=key, module=args.extend)
        end = await wait(key)
        if (
            end["artifacts"]["partition"] != first["artifacts"]["partition"]
            or end["completed"].count("partition") != 1
        ):
            raise ValueError("分区被重复构建")
        print("REUSE OK", end["completed"], flush=True)


async def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--character", default="char01")
    p.add_argument("--driver", choices=("morph", "material"), default="morph")
    p.add_argument("--extend", choices=("glb", "fbx", "ue", "full"))
    p.add_argument("--job", nargs="+", help="只验证已有的形态键 UE 作业")
    p.add_argument("--both", action="store_true", help="并行发起两次默认构建并比较与预览")
    p.add_argument("--config", type=Path, default=ROOT / "MCP.local.json")
    args = p.parse_args()
    config = json.loads(args.config.read_text("utf-8-sig"))["mcpServers"]["facelab"]
    async with stdio_client(StdioServerParameters(**config)) as (reader, writer):
        async with ClientSession(reader, writer) as session:
            await session.initialize()
            await test(session, args)


if __name__ == "__main__":
    asyncio.run(main())
