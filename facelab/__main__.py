"""FaceLab 命令行入口。成功时标准输出仅为 JSON，serve 使用 MCP 协议。"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path
from typing import Any

from . import api
from .config import ROOT, Settings, load, save
from .jobs import Record
from .preview import PRESETS
from .stages import TITLES


def parser() -> argparse.ArgumentParser:
    cli = argparse.ArgumentParser(prog="facelab", description="从二次元角色 GLB 构建可驱动资产")
    cli.add_argument("--config", type=Path, help="角色与工具配置文件")
    sub = cli.add_subparsers(required=True, dest="action")
    sub.add_parser("list", help="角色、环境与模块")
    sub.add_parser("serve", help="启动本地 stdio MCP")
    sub.add_parser("mcp-config", help="生成本机 MCP 配置，不改客户端")
    start = sub.add_parser("build", help="新建任务，默认全流程")
    start.add_argument("character")
    start.add_argument("--target", choices=TITLES, default="full")
    start.add_argument("--driver", choices=["morph", "material"], default="morph")
    start.add_argument("--chin", type=float)
    start.add_argument("--strength", type=float, default=1.0)
    start.add_argument("--no-qa", action="store_true")
    more = sub.add_parser("step", help="按需执行后续模块")
    more.add_argument("job_id")
    more.add_argument("module", choices=TITLES)
    more.add_argument("--single", action="store_true", help="只运行一个模块")
    for item in (start, more):
        item.add_argument("--background", action="store_true")
    check = sub.add_parser("status", help="读取作业进度")
    check.add_argument("job_id")
    check.add_argument("--wait", type=int, default=0)
    shot = sub.add_parser("preview", help="拍摄 UE 预览")
    shot.add_argument("job_id")
    shot.add_argument("preset", choices=PRESETS, default="front", nargs="?")
    shot.add_argument("--options", type=json.loads, help="JSON 姿势参数")
    compare = sub.add_parser("compare", help="比对已完成作业和基线")
    compare.add_argument("job_id")
    sub.add_parser("regress", help="重新构建两个基准角色并比对基线")
    return cli


def regress(cfg: Settings) -> Record:
    """依次构建两个基线角色，一个失败时继续检查另一个角色。"""
    results = {}
    for key in ("char01", "char02"):
        try:
            print(f"正在构建 {key}", file=sys.stderr, flush=True)
            state = api.build(cfg, key)
            if state["state"] == "failed":
                results[key] = dict(passed=False, build=state)
            else:
                results[key] = api.regression(cfg, state["job_id"])
        except (OSError, RuntimeError, ValueError, KeyError) as exc:
            results[key] = dict(passed=False, error=str(exc))
    return dict(passed=all(r["passed"] for r in results.values()), characters=results)


def dispatch(cfg: Settings, args: argparse.Namespace) -> dict[str, Any]:
    action = args.action
    if action == "list":
        return api.catalog(cfg)
    if action == "build":
        return api.build(
            cfg,
            args.character,
            args.target,
            args.driver,
            args.chin,
            args.strength,
            not args.no_qa,
            background=args.background,
        )
    if action == "step":
        return api.extend(
            cfg, args.job_id, args.module, single=args.single, background=args.background
        )
    if action == "status":
        return api.status(cfg, args.job_id, args.wait)
    if action == "preview":
        return asyncio.run(api.render(cfg, args.job_id, args.preset, args.options))
    if action == "compare":
        return api.regression(cfg, args.job_id)
    if action == "regress":
        return regress(cfg)
    if action == "mcp-config":
        content = api.mcp_config(cfg)
        save(ROOT / "MCP.local.json", content)
        return content
    raise ValueError("命令未实现")


def main() -> int:
    args = parser().parse_args()
    try:
        cfg = load(args.config)
        if args.action == "serve":
            from .server import service

            service(cfg).run(transport="stdio")
            return 0
        result = dispatch(cfg, args)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return int(result.get("state") == "failed" or result.get("passed") is False)
    except (OSError, RuntimeError, ValueError, KeyError, TypeError) as exc:
        print(json.dumps(dict(state="failed", error=str(exc)), ensure_ascii=False))
        return 1


if __name__ == "__main__":
    sys.exit(main())
