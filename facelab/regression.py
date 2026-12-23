"""离线核对 FaceLab 双角色的几何、导入记录和 UE 画面。"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import struct
import zipfile
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "baseline.json"
LIMITS = {"mae": 1.5, "changed_fraction": 0.005, "tile_mae": 12.0}
Report = dict[str, Any]


def _read(path: Path) -> Report:
    value = json.loads(path.read_bytes())
    if not isinstance(value, dict):
        raise ValueError(f"{path.name} 须为 JSON 对象")
    return value


def _sha(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _fingerprint(data: Any) -> str:
    return hashlib.sha256(json.dumps(data, sort_keys=True, allow_nan=False).encode()).hexdigest()


def _model(path: Path) -> Report:
    """读取二进制 GLB 本身。单独为骨架、网格、权重和稀疏形态键建立指纹。"""
    raw = path.read_bytes()
    magic, version, length, size, tag = struct.unpack_from("<4sIII4s", raw)
    if (magic, version, length, tag) != (b"glTF", 2, len(raw), b"JSON"):
        raise ValueError("GLB 文件头或长度错误")
    doc = json.loads(raw[20 : 20 + size])
    block_size, block_tag = struct.unpack_from("<I4s", raw, 20 + size)
    buf = memoryview(raw)[28 + size :]
    if block_tag != b"BIN\0" or block_size != len(buf):
        raise ValueError("GLB 二进制段损坏")

    def view(index: int) -> memoryview:
        item = doc["bufferViews"][index]
        offset = item.get("byteOffset", 0)
        end = offset + item["byteLength"]
        if item["buffer"] != 0 or item.get("byteStride") or not 0 <= offset < end <= len(buf):
            raise ValueError("需要连续的内嵌数据")
        return buf[offset:end]

    def digest(index: int) -> str:
        acc = doc["accessors"][index]
        parts = [acc] if "bufferView" in acc else []
        if "sparse" in acc:
            parts.extend([acc["sparse"]["indices"], acc["sparse"]["values"]])
        # 忽略数据段在文件中的绝对位置，保留稀疏索引与实际变形数据。
        meta = {k: acc[k] for k in ("count", "componentType", "type")}
        return _fingerprint(
            [meta, [hashlib.sha256(view(v["bufferView"])).hexdigest() for v in parts]]
        )

    def vectors(index: int, dtype: str) -> np.ndarray:
        acc = doc["accessors"][index]
        if acc["type"] != "VEC4" or acc["componentType"] != {"u1": 5121, "<f4": 5126}[dtype]:
            raise ValueError("蒙皮数据格式变化")
        return np.frombuffer(
            view(acc["bufferView"]),
            dtype=dtype,
            offset=acc.get("byteOffset", 0),
            count=4 * acc["count"],
        ).reshape(-1, 4)

    (mesh,) = doc["meshes"]
    (skin,) = doc["skins"]
    joints = [doc["nodes"][j]["name"] for j in skin["joints"]]
    names = mesh["extras"]["targetNames"]
    skeleton = {
        "joints": joints,
        "sha256": _fingerprint([doc["nodes"], skin, digest(skin["inverseBindMatrices"])]),
    }
    surfaces, weights, targets = [], [], []
    for part in mesh["primitives"]:
        attrs = part["attributes"]
        mat = doc["materials"][part["material"]]
        indices = part["indices"]
        n = doc["accessors"][attrs["POSITION"]]["count"]
        surfaces.append(
            {
                "slot": mat["name"],
                "vertices": n,
                "triangles": doc["accessors"][indices]["count"] // 3,
                "uv": mat["pbrMetallicRoughness"]["baseColorTexture"].get("texCoord", 0),
                "indices": digest(indices),
                "attributes": {
                    k: digest(i) for k, i in attrs.items() if k not in ("JOINTS_0", "WEIGHTS_0")
                },
            }
        )
        ids = vectors(attrs["JOINTS_0"], "u1")
        w = vectors(attrs["WEIGHTS_0"], "<f4")
        if len(ids) != n or len(w) != n or not np.isfinite(w).all():
            raise ValueError(f"{mat['name']} 权重数量错误或非有限")
        active = np.unique(ids[w > 0])
        weights.append(
            {
                "max_influences": int((w > 0).sum(axis=1).max()),
                "used_joints": [joints[i] for i in active],
                "sum_error": float(np.abs(w.sum(axis=1, dtype=np.float64) - 1).max()),
                "minimum": float(w.min()),
                "joints_sha256": digest(attrs["JOINTS_0"]),
                "weights_sha256": digest(attrs["WEIGHTS_0"]),
            }
        )
        targets.append(
            _fingerprint([{k: digest(i) for k, i in key.items()} for key in part["targets"]])
        )
    return {
        "sha256": hashlib.sha256(raw).hexdigest(),
        "skeleton": skeleton,
        "surfaces": surfaces,
        "weights": weights,
        "morphs": {"names": names, "deltas": targets},
    }


def _pixels(
    reference: bytes, current: bytes, size: tuple[int, int], *, panel: bool = False
) -> Report:
    """以每帧 RGB 误差、显著变化面积和局部图块误差捕捉不同尺度的退化。"""

    def rgb(data: bytes) -> np.ndarray:
        with Image.open(io.BytesIO(data)) as im:
            if im.format != "PNG" or im.size != size:
                raise ValueError(f"需要 {size[0]}×{size[1]} PNG，实际为 {im.size} {im.format}")
            return np.asarray(im.convert("RGB"), dtype=np.int16)

    old = rgb(reference)
    if current == reference and not panel:
        return {"passed": True, "mae": 0.0, "changed_fraction": 0.0, "tile_mae": 0.0}
    actual = rgb(current)
    title = {}
    if panel:
        # 面板改名。只在参考图上替换固定字样，实测图的所有像素仍参与检查。
        badge = FIXTURE.with_name("panel-title.png").read_bytes()
        if hashlib.sha256(badge).hexdigest() != (
            "93ac6ad77f03ade7a23d8999ca7cc5da1421e4813416cf68b1aca9efecb6e56b"
        ):
            raise ValueError("面板标题参考图校验失败")
        title = {
            "reference_title_xywh": [101, 55, 53, 28],
            "raw_mae": float(np.abs(old - actual).mean()),
        }
        with Image.open(io.BytesIO(badge)) as image:
            old[55:83, 101:154] = np.asarray(image.convert("RGB"))
    diff = np.abs(old - actual)
    # 仅 RGB 参与比较。50 像素网格可整除当前的 1600×1000 图幅。
    h, w = diff.shape[:2]
    tile = diff.reshape(h // 50, 50, w // 50, 50, 3).mean(axis=(1, 3, 4))
    metrics = {
        "mae": float(diff.mean()),
        "changed_fraction": float((diff.max(axis=2) > 24).mean()),
        "tile_mae": float(tile.max()),
    }
    failed = [k for k, ceiling in LIMITS.items() if metrics[k] > ceiling]
    return {**metrics, **title, "passed": not failed, "exceeded": failed}


def _frames(proof: Path, archive: zipfile.ZipFile, ref: Report) -> Report:
    """逐张按名称核对截图，报告缺帧、多帧、损坏及超阈值原因。"""
    names = set(ref["frames"])
    actual = {p.name for p in proof.glob("*.png") if p.is_file()}
    result: Report = {
        "missing": sorted(names - actual),
        "extra": sorted(actual - names),
        "limits": LIMITS.copy(),
        "frames": {},
    }
    for name in sorted(names & actual):
        try:
            original = archive.read(ref["prefix"] + name)
            current = (proof / name).read_bytes()
            info = _pixels(
                original,
                current,
                tuple(ref["size"]),
                panel=name in {"Custom_Panel.png", "MToon_Panel.png"},
            )
        except (
            ValueError,
            OSError,
            KeyError,
            zipfile.BadZipFile,
            Image.DecompressionBombError,
        ) as exc:
            info = {"passed": False, "error": str(exc)}
        result["frames"][name] = info
    result["failed"] = [k for k, v in result["frames"].items() if not v["passed"]]
    result["passed"] = not (result["extra"] or result["missing"] or result["failed"])
    result["count"] = len(result["frames"])
    return result


def compare(character: str, run: Path, evidence: Path) -> dict:
    """比较一份完整作业与指定角色的当前基线，仅读取文件。

    Args:
        character: 固定样例编号 char01 或 char02。
        run: 含 summary.json 的完整 UE 作业目录。
        evidence: 固定截图包 Baseline.zip。

    Returns:
        可直接序列化的结果。passed 为所有检查的合取，checks 为逐项中文说明。
        文件缺失或损坏也会产生失败检查，其他独立检查继续执行。
    """
    run, evidence = Path(run), Path(evidence)
    checks: list[Report] = []
    result: Report = {"character": character, "passed": False, "checks": checks}

    def check(name: str, ok: bool, detail: str) -> None:
        checks.append({"name": name, "passed": bool(ok), "detail": detail})

    try:
        fixture = _read(FIXTURE)
        ref = fixture["characters"][character]
    except (ValueError, KeyError, OSError, TypeError) as exc:
        check("选择基线", False, f"请确认样例编号和 fixtures/baseline.json，{exc}")
        return result

    def record(path: str) -> Report:
        try:
            return _read(run / path)
        except (OSError, ValueError) as exc:
            check("读取作业记录", False, f"无法读取 {path}，{exc}")
            return {}

    summary = record("summary.json")
    preflight = record("ready/preflight.json")
    export = record("export/run.json")
    imported = record("export/logs/morphs.json")
    fbx = record("export/ue/ue.json")
    shapes = record("export/game/shapes.json")
    model = ref["model"]
    names = model["morphs"]["names"]
    options = {"reference": False, **summary}
    errors = [k for k, v in ref["inputs"].items() if options.get(k) != v]
    if preflight.get("sha256") != ref["inputs"]["input_sha256"]:
        errors.append("原始模型")
    if preflight.get("prepared_sha256") != ref["prepared_sha256"]:
        errors.append("预处理指纹")
    try:
        if _sha(run / "ready/Source.glb") != ref["prepared_sha256"]:
            errors.append("预处理模型")
    except OSError:
        errors.append("未找到 ready/Source.glb")
    check(
        "输入与配置",
        not errors,
        "模型、正面参考和下巴设置一致" if not errors else "变化项为 " + "、".join(errors),
    )
    review = summary.get("review")
    valid = isinstance(review, list) and all(isinstance(k, str) for k in review)
    current = set(review) if valid else set()
    old = set(ref["review"])
    added, removed = sorted(current - old), sorted(old - current)
    result["review"] = {"current": sorted(current), "added": added, "removed": removed}
    check(
        "人工复核清单",
        valid and sorted(review) == ref["review"],
        f"本次有 {len(current)} 项待人工复核，新增 {added}，移除 {removed}"
        if valid
        else "复核清单缺失或无效",
    )
    complete = (
        summary.get("state") == ("review" if current else "ok")
        and summary.get("target") in ("ue", "full")
        and summary.get("driver") == export.get("driver") == "morph"
    )
    check(
        "完整作业",
        complete,
        "UE 形态键作业已完成" if complete else "需要完成 UE 形态键构建并保留复核记录",
    )

    try:
        actual = result["model"] = _model(run / "export/game/Aoi.glb")
        linked = actual["sha256"] == model["sha256"] and all(
            doc.get("glb_sha256") == actual["sha256"] for doc in (summary, export, fbx, shapes)
        )
        check(
            "最终 GLB 指纹",
            linked,
            "模型与各阶段记录一致"
            if linked
            else f"模型或阶段记录不符，预期 {model['sha256']}，实测 {actual['sha256']}",
        )
        for k, title, text in (
            ("skeleton", "骨架", "23 个关节的名称、层级、变换和逆绑定矩阵一致"),
            ("surfaces", "网格", "两材质、顶点、三角索引、法线及 UV 一致"),
            ("weights", "蒙皮", "关节索引与权重一致，每顶点最多四个影响骨骼"),
            ("morphs", "形态键", "38 个名称、顺序和实际变形数据一致"),
        ):
            ok = actual[k] == model[k]
            check(title, ok, text if ok else f"{title}数据与基线不一致，见 model.{k}")
    except (ValueError, OSError, KeyError, IndexError, TypeError, struct.error) as exc:
        check("读取 GLB", False, f"无法解析最终模型，{exc}")

    try:
        neutral = _sha(run / "export/neutral/Aoi.glb")
        ok = (
            neutral
            == ref["neutral_sha256"]
            == shapes.get("source_sha256")
            == summary.get("neutral_sha256")
            == export.get("neutral_sha256")
        )
        check("中性模型", ok, "形态键的来源一致" if ok else "中性 GLB 或来源记录不一致")
        # FBX 可含导出时间，只核对本次二进制与本次回读记录。
        same_fbx = (
            _sha(run / "export/ue/Aoi.fbx") == fbx.get("fbx_sha256") == export.get("fbx_sha256")
        )
        fbx_ok = (
            same_fbx
            and fbx.get("shape_names") == names
            and fbx.get("shape_count") == 38
            and fbx.get("faces_per_material") == [v["triangles"] for v in model["surfaces"]]
        )
        check(
            "FBX 回读",
            fbx_ok,
            "文件、材质面数和 38 个形态键一致" if fbx_ok else "FBX 文件或回读的面数、形态键变化",
        )
    except OSError as exc:
        check("中性或 FBX 文件", False, str(exc))

    ue_names = imported.get("names")
    ue_ok = (
        isinstance(ue_names, list)
        and sorted(ue_names, key=str) == sorted(names)
        and imported.get("count") == 38
        and imported.get("recompute_normals") is False
        and imported.get("slots") == ["AutoBody", "AutoFace"]
        and all(
            doc.get("shape_names") == names
            and doc.get("shape_count") == 38
            and doc.get("ue_shape_count") == doc.get("fbx_shape_count") == 38
            for doc in (summary, export)
        )
        and isinstance(shapes.get("keys"), dict)
        and set(shapes["keys"]) == set(names)
    )
    check(
        "UE 导入",
        ue_ok,
        "导入 38 键、两个材质槽并保留法线" if ue_ok else "检查形态名称和数量、材质槽、法线重算开关",
    )
    try:
        log = (run / "export/logs/preview.log").read_text("utf-8", errors="replace")
        runtime = (
            all(
                doc.get("runtime_verified") is True
                and doc.get("runtime_channels") == 15
                and isinstance(doc.get("runtime_bindings"), int)
                and doc["runtime_bindings"] > 0
                for doc in (summary, export)
            )
            and export.get("manual") == 5
            and export.get("correctives") == 18
            and export.get("checked_frames") == 52
            and all(
                token in log
                for token in (
                    "AOI_MORPH enabled=1 matched=15 total=38",
                    "AOI_MANUAL matched=5",
                    "AOI_CORRECTIVES enabled=1 matched=18",
                    "AOI_STYLE MToon",
                    "AOI_STYLE Custom",
                )
            )
            and not any(
                token in log
                for token in (
                    "AOI_BIND_FAILED",
                    "Failed to compile Material",
                    "AOI_MISSING_TOON",
                    "AOI_NO_FRAME",
                )
            )
        )
        check(
            "运行时绑定",
            runtime,
            "15 个常规、5 个手动、18 个修正通道已绑定"
            if runtime
            else "运行验证未完成，或日志与 38 键、52 帧记录不一致",
        )
    except OSError as exc:
        check("运行时绑定", False, f"缺少预览日志，{exc}")
    try:
        if _sha(evidence) != fixture["evidence_sha256"]:
            raise ValueError("证据包 SHA-256 与基线清单不符")
        with zipfile.ZipFile(evidence) as archive:
            shots = _frames(run / "export/AoiLab/Saved/Proof", archive, ref["screens"])
            # 已经运行的附加模块也必须复验。只有输入指纹不同的记录字段单独校验。
            folder = ref["screens"]["prefix"].removesuffix("UE/")
            if "motion" in summary.get("completed", []):
                actual_motion = record("motion/trace.json")
                expected_motion = json.loads(archive.read(folder + "motion.json"))
                same = actual_motion == expected_motion and actual_motion.get("frames") == 240
                check(
                    "动作回读", same, "240 帧指令和权重一致" if same else "检查逐帧指令及形态权重"
                )
            if "contact" in summary.get("completed", []):
                contact = record("contact/contact.json")
                expected = json.loads(archive.read(folder + "contact.json"))
                source_ok = contact.pop("glb_sha256", "") == model["sha256"] and contact.pop(
                    "shapes_sha256", ""
                ) == _sha(run / "export/game/shapes.json")
                same = source_ok and contact == expected and contact.get("distinct_poses") == 91
                check("口腔接触", same, "91 个姿势结果一致" if same else "检查口底、牙舌和输入来源")
        result["screenshots"] = shots
        reasons = []
        if shots["missing"]:
            reasons.append("缺少 " + "、".join(shots["missing"]))
        if shots["extra"]:
            reasons.append("多出 " + "、".join(shots["extra"]))
        titles = {
            "mae": "全图平均误差",
            "changed_fraction": "显著变化面积",
            "tile_mae": "局部平均误差",
        }
        for filename in shots["failed"]:
            frame = shots["frames"][filename]
            why = [
                f"{titles[k]} {frame[k]:.5f} 超过 {LIMITS[k]}" for k in frame.get("exceeded", [])
            ]
            reasons.append(filename + " " + (frame.get("error") or "，".join(why)))
        reason = "。".join(reasons)
        check(
            "52 张画面",
            shots["passed"],
            "两种风格各 26 张，逐帧 RGB 差异在容差内" if shots["passed"] else reason,
        )
    except (ValueError, KeyError, OSError, zipfile.BadZipFile) as exc:
        check("52 张画面", False, f"无法核对基线，{exc}")
    result["passed"] = all(c["passed"] for c in checks)
    return result


def main() -> int:
    """输出 JSON 并以 0 表示通过，1 表示回归失败。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--character", choices=("char01", "char02"), required=True)
    parser.add_argument("--run", type=Path, required=True)
    parser.add_argument("--evidence", type=Path, required=True)
    parser.add_argument("--out", "--output", type=Path)
    args = parser.parse_args()
    report = compare(args.character, args.run, args.evidence)
    text = json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text + "\n", encoding="utf-8")
    else:
        print(text)
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
