"""Local eye-normal MCP service. No UE process or preview service required."""
import argparse
import asyncio
from dataclasses import dataclass
import hashlib
import json
import math
import os
from pathlib import Path
import struct
import subprocess
import sys
import time
import uuid

from mcp.server.lowlevel import Server
from mcp.server.stdio import stdio_server
from mcp.types import Tool, ToolAnnotations

TOOL = "aoi_fix_eye_normals"
SCHEMA = {
    "type": "object", "additionalProperties": False, "properties": {
        "strength": {"type": "number", "exclusiveMinimum": 0, "maximum": 1, "default": 1,
                     "description": "Blend from original normals towards the registered eye targets."},
        "fbx": {"type": "boolean", "default": False,
                "description": "Also use registered Blender for FBX export and normal audit."},
    },
}
GLB_FILES = ("game/Aoi.glb", "game/normals.json")
FBX_FILES = ("ue/Aoi.fbx", "ue/AutoBody.png", "ue/AutoFace.png", "ue/ue.json", "ue/normals_fbx.json")


def local(value):
    p = Path(value)
    if not p.is_absolute() or str(p).startswith(("\\\\", "//")):
        raise ValueError("Specify an absolute local path")
    p = p.resolve()
    if str(p).startswith(("\\\\", "//")):
        raise ValueError("Use a local drive")
    return p


def check(p, file=True):
    if p.resolve() != p:
        raise ValueError(f"Redirected location: {p}")
    if file and (not p.is_file() or not p.stat().st_size):
        raise FileNotFoundError(p)
    if not file and p.exists() and not p.is_dir():
        raise NotADirectoryError(p)
    return p


def sha(p):
    with check(p).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def preflight(glb):
    # The exporter writes PNGs named after the materials. Validate these names
    # and require a self-contained binary GLB before passing it to Blender.
    with check(glb).open("rb") as stream:
        magic, version, total, size, kind = struct.unpack("<4sIII4s", stream.read(20))
        if (magic, version, total, kind) != (b"glTF", 2, glb.stat().st_size, b"JSON") or size > total-20:
            raise ValueError("Expected a GLB 2.0 file")
        doc = json.loads(stream.read(size))
    if [m["name"] for m in doc["materials"]] != ["AutoBody", "AutoFace"]:
        raise ValueError("Expected AutoBody and AutoFace materials in this order")
    if any("uri" in node for key in ("buffers", "images") for node in doc[key]):
        raise ValueError("External GLB resources are disabled")


def save(path, obj):
    with path.open("x", encoding="utf-8", newline="\n") as out:
        json.dump(obj, out, indent=2, allow_nan=False, ensure_ascii=False)
        out.write("\n")


@dataclass(frozen=True)
class Config:
    input: Path
    eyes: Path
    kit: Path
    runs: Path
    blender: Path | None = None

    def verify(self, fbx=False):
        check(self.input)
        check(self.eyes)
        check(self.runs, file=False)
        check(self.kit / "fix.py")
        check(self.kit / "build.py")
        if fbx:
            if self.blender is None:
                raise ValueError("FBX requires --blender when starting the server")
            check(self.blender)
            check(self.kit / "ue_export.py")
            check(self.kit / "audit_fbx.py")


async def execute(command, folder, tag):
    log = folder / (tag + ".log")
    env = dict(os.environ, TMP=str(folder), TEMP=str(folder), TMPDIR=str(folder))
    env.pop("PYTHONOPTIMIZE", None)
    with log.open("xb") as out:
        child = await asyncio.create_subprocess_exec(
            *map(str, command), cwd=folder, env=env, stdin=subprocess.DEVNULL,
            stdout=out, stderr=subprocess.STDOUT,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        try:
            code = await asyncio.wait_for(child.wait(), timeout=300)
        except (asyncio.CancelledError, TimeoutError) as exc:
            if child.returncode is None:
                try:
                    child.kill()
                except ProcessLookupError:
                    pass
                await child.wait()
            if isinstance(exc, TimeoutError):
                raise TimeoutError(f"Timeout in {log}") from exc
            raise
    if code:
        raise RuntimeError(f"{tag} exited with code {code}. See {log}")


async def process(config, strength, fbx):
    config.verify(fbx)
    preflight(config.input)
    source = {"glb": sha(config.input), "eyes": sha(config.eyes)}
    start = time.perf_counter()
    folder = config.runs / uuid.uuid4().hex
    folder.mkdir(parents=True, exist_ok=False)
    check(folder, file=False)
    game, ue = folder / "game", folder / "ue"
    tasks = [("fix", [sys.executable, "-I", "-B", "-X", "utf8", config.kit/"fix.py",
                      "--input", config.input, "--eyes", config.eyes,
                      "--out", game, "--strength", str(strength)])]
    if fbx:
        blender = [config.blender, "-b", "--factory-startup", "--disable-autoexec", "--python-exit-code", "1", "-P"]
        tasks += [
            ("export", [*blender, config.kit/"ue_export.py", "--", game, ue]),
            ("audit", [*blender, config.kit/"audit_fbx.py", "--", config.input, game/"Aoi.glb", ue/"Aoi.fbx"]),
        ]
    params = dict(strength=strength, fbx=fbx)
    save(folder/"request.json", dict(parameters=params, inputs_sha256=source,
                                    argv={tag:list(map(str, command)) for tag,command in tasks}))
    result = dict(run_dir=str(folder), result=str(folder/"result.json"),
                  parameters=params, inputs_sha256=source)
    try:
        for tag, command in tasks:
            config.verify(fbx)
            check(folder, file=False)
            await execute(command, folder, tag)
            if tag == "fix":
                preflight(game/"Aoi.glb")
                info = json.loads(check(game/"normals.json").read_bytes())
                if not (info["outside_normals_byte_identical"] and info["guard_changes"] == 0
                        and info["source_sha256"] == source["glb"] and info["eyes_sha256"] == source["eyes"]
                        and info["result_sha256"] == sha(game/"Aoi.glb")):
                    raise ValueError("Failed the eye-normal integrity check")
        if sha(config.input) != source["glb"] or sha(config.eyes) != source["eyes"]:
            raise ValueError("An input file changed during processing")
        names = GLB_FILES + (FBX_FILES if fbx else ())
        hashes = {name:sha(folder/name) for name in names}
        if fbx:
            export = json.loads((ue/"ue.json").read_bytes())
            audit = json.loads((ue/"normals_fbx.json").read_bytes())
            if not (export["glb_sha256"] == audit["result_sha256"] == hashes["game/Aoi.glb"]
                    and audit["fbx_sha256"] == hashes["ue/Aoi.fbx"]
                    and audit["source_sha256"] == source["glb"]
                    and all(audit[key]["all_face_error_deg"]["max"] < 1.0
                            for key in ("fbx_encoded", "blender_reimport"))):
                raise ValueError("Invalid FBX audit report")
        result.update(ok=True, files=list(names), sha256=hashes, glb=str(game/"Aoi.glb"),
                      fbx=str(ue/"Aoi.fbx") if fbx else None,
                      changed_normals=info["changed_records"], elapsed_seconds=round(time.perf_counter()-start, 3))
    except (Exception, asyncio.CancelledError) as exc:
        if folder.resolve() == folder:
            save(folder/"result.json", dict(**result, ok=False, error=str(exc) or type(exc).__name__))
        if isinstance(exc, asyncio.CancelledError):
            raise
        raise RuntimeError(f"{exc}. Run directory: {folder}") from exc
    save(folder/"result.json", result)
    return result


async def serve(config):
    config.verify(config.blender is not None)
    app = Server("aoi-eye-normals")
    queue = asyncio.Lock()

    @app.list_tools()
    async def tools():
        fbx = "FBX enabled." if config.blender else "FBX unavailable in this session."
        return [Tool(name=TOOL, description=(
            "Apply eye-normal correction to the registered character and write a new local GLB "
            "and verification report. " + fbx), inputSchema=SCHEMA,
            annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False,
                                        idempotentHint=False, openWorldHint=False))]

    @app.call_tool(validate_input=True)
    async def call(name, arguments):
        if name != TOOL or set(arguments).difference(SCHEMA["properties"]):
            raise ValueError("Unknown tool or unexpected argument")
        strength = arguments.get("strength", 1.0)
        fbx = arguments.get("fbx", False)
        if (type(strength) not in (int, float) or not 0 < strength <= 1
                or not math.isfinite(strength) or type(fbx) is not bool):
            raise ValueError("Expected strength in (0,1] and a boolean fbx")
        async with queue:
            return await process(config, float(strength), fbx)

    async with stdio_server() as (read, write):
        await app.run(read, write, app.create_initialization_options())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("input", "eyes", "kit", "runs", "blender"):
        parser.add_argument("--" + name, type=local, required=name != "blender")
    asyncio.run(serve(Config(**vars(parser.parse_args()))))

