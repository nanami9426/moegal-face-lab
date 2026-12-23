"""从真实 UE 截图导出离线双角色对照页。"""

from __future__ import annotations

import argparse
import base64
import zipfile
from html import escape
from pathlib import Path

from .api import completed
from .config import Settings, load, read
from .regression import FIXTURE, compare

HEAD = """<!doctype html>
<html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>FaceLab · 双角色对照</title>
<style>
*{box-sizing:border-box} body{font:16px/1.65 "Microsoft YaHei",sans-serif;color:#30262e;
background:#fbf8f5;margin:auto;padding:4vw;max-width:1660px}
h1,h2{letter-spacing:-.02em;margin:.25em 0}h1{font-size:clamp(30px,4vw,52px)}
small,b{color:#893c4f;font-weight:bold} small{letter-spacing:.12em}
section{margin:3em 0;border-top:1px solid #dccfcb;padding-top:1.6em}
p,figcaption{color:#695d63}fieldset{border:0;margin:0;padding:0;min-width:0}legend{margin:0 0 .7em}
input{position:absolute;opacity:0}label{display:inline-block;padding:.45em .85em;margin:0 .4em .8em 0;
background:#ede5e3;cursor:pointer;border-radius:6px;font-size:14px}
input:checked+label,label:hover{background:#713746;color:white}input:focus-visible+label{outline:2px solid}
article{display:none;margin:.6em 0}figure{margin:0}img{display:block;width:100%;border-radius:9px}
figcaption{padding:.5em 0}summary{cursor:pointer}li{margin:.4em 0}
.pair{display:grid;grid-template-columns:1fr 1fr;gap:1em}
@media(max-width:710px){.pair{grid-template-columns:1fr}}
</style>
<small>FACELAB &nbsp; / &nbsp; UE &nbsp; · &nbsp; MTOON &amp; CUSTOM</small>
<h1>双角色画面对照</h1>
<p>选择一个动作，按相同机位检查眉眼、口腔和侧脸。左侧为基线，右侧为本次构建。窄屏按从上到下排列。
图像来自 Unreal Engine 的 1600 × 1000 原始截图。误差以 0 到 255 的 RGB 通道值计算。</p>
"""

VIEWS = {
    "MToon_Mix.png": "说话与眨眼",
    "MToon_Neutral.png": "正面",
    "MToon_Blink.png": "闭眼",
    "MToon_Profile.png": "侧脸",
    "MToon_Low.png": "仰视",
    "Custom_Mix.png": "自定义材质",
}


def _figure(data: bytes, label: str) -> str:
    src = base64.b64encode(data).decode("ascii")
    return (
        f"<figure><figcaption>{label}</figcaption>"
        f'<img loading="lazy" alt="{label}" src="data:image/png;base64,{src}"></figure>'
    )


def section(cfg: Settings, token: str, role: str) -> str:
    """对一次完整构建重新执行回归并并排展示参考和实测截图。

    Args:
        cfg: 包含封存基线和作业目录的本地配置。
        token: 已完成的 UE 形态键任务 ID。
        role: 预期的角色 ID，用来避免把两次构建放错位置。

    Returns:
        包含单角色指标、画面对照和检查清单的 HTML 片段。
    """
    job = completed(cfg, token)
    if read(job / "summary.json")["character"] != role:
        raise ValueError(f"请指定 {role} 对应的作业")
    result = compare(role, job, cfg.evidence)
    if not result.get("screenshots", {}).get("frames"):
        raise ValueError(f"请先检查 {role} 的基线包和 UE 截图")
    frames = result["screenshots"]["frames"]
    if not all("mae" in frames.get(k, {}) for k in VIEWS):
        raise ValueError(f"{role} 缺少对照所需的截图，请检查回归报告")
    checks = result["checks"]
    count = sum(c["passed"] for c in checks)
    matched = sum(f["passed"] for f in frames.values())
    title = escape(cfg.characters[role].name)
    note = "通过" if result["passed"] else "有差异"
    head = (
        f"<section><small>{role.upper()} &nbsp; / &nbsp; {token}</small><h2>{title}</h2>"
        f"<p><b>{note} · {count}/{len(checks)} 项</b>　画面 {matched}/52　"
        f"美术复核 {len(result['review']['current'])} 项　新增 {len(result['review']['added'])} 项</p>"
        "<fieldset><legend>选择动作（默认 MToon）</legend>"
    )
    controls, panels, rules = [], [], []
    prefix = read(FIXTURE)["characters"][role]["screens"]["prefix"]
    with zipfile.ZipFile(cfg.evidence) as archive:
        for n, (name, caption) in enumerate(VIEWS.items()):
            key = f"{role}-{n}"
            checked = " checked" if n == 0 else ""
            controls.append(
                f'<input type="radio" id="{key}" name="{role}"{checked}>'
                f'<label for="{key}">{caption}</label>'
            )
            rules.append(f"#{key}:checked ~ #view-{key}{{display:block}}")
            base = _figure(archive.read(prefix + name), f"基线 · {caption}")
            current = _figure(
                (job / "export/AoiLab/Saved/Proof" / name).read_bytes(), f"本次 · {caption}"
            )
            panels.append(
                f'<article id="view-{key}"><div class="pair">{base}{current}</div>'
                f"<p>{name}　平均绝对误差 {frames[name]['mae']:.4f}　"
                f"最大局部误差 {frames[name]['tile_mae']:.4f}</p></article>"
            )
    items = "".join(
        f"<li>{'通过' if c['passed'] else '异常'} · {escape(c['name'])}　{escape(c['detail'])}</li>"
        for c in checks
    )
    return "".join(
        [
            head,
            "<style>",
            *rules,
            "</style>",
            *controls,
            *panels,
            f"</fieldset><details><summary>展开检查明细</summary><ul>{items}</ul></details></section>",
        ]
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("char01", help="长直发任务 ID")
    parser.add_argument("char02", help="双丸子头任务 ID")
    parser.add_argument("--config", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if args.out.suffix.lower() != ".html" or args.out.exists():
        parser.error("请提供尚未使用的 .html 文件名")
    cfg = load(args.config)
    body = section(cfg, args.char01, "char01") + section(cfg, args.char02, "char02")
    footer = """<p>每名角色固定检查 26 张 MToon 与 26 张自定义材质截图。页面从中精选 6 组。
控制面板的固定标题按当前界面核对，所有画面采用相同阈值。
动作回读比较逐帧指令和权重，口腔接触检查比较姿势数据。</p></html>"""
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("x", encoding="utf-8") as handle:
        handle.write(HEAD + body + footer)
    print(args.out.resolve())


if __name__ == "__main__":
    main()
