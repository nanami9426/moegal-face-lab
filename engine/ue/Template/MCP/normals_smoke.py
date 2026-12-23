"""Run the local eye-normal stdio MCP service and re-read its generated files."""
import argparse
import asyncio
from datetime import timedelta
import hashlib
import json
from pathlib import Path
import re
import sys

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


async def test(input, eyes, kit, runs, blender, fbx, strength):
    if fbx and not blender:
        raise ValueError("Pass --blender <absolute executable> with --fbx")
    server = Path(__file__).resolve().with_name("normals_server.py")
    args = ["-B", "-X", "utf8", str(server), "--input", str(input), "--eyes", str(eyes),
            "--kit", str(kit), "--runs", str(runs)]
    if blender:
        args += ["--blender", str(blender)]
    source = dict(glb=sha(input), eyes=sha(eyes))
    before = set(runs.iterdir()) if runs.exists() else set()
    command = StdioServerParameters(command=sys.executable, args=args)
    async with stdio_client(command) as streams:
        async with ClientSession(*streams) as client:
            greeting = await client.initialize()
            tools = (await client.list_tools()).tools
            name = "aoi_fix_eye_normals"
            assert [tool.name for tool in tools] == [name]
            assert not tools[0].inputSchema["additionalProperties"]
            invalid = [{"strength":0}, {"strength":1.1}, {"fbx":1}, {"input":"override"}, {"runs":"override"}]
            if not blender:
                invalid.append({"fbx":True})
            for bad in invalid:
                assert (await client.call_tool(name, bad)).isError
            assert before == (set(runs.iterdir()) if runs.exists() else set())
            result = await client.call_tool(name, dict(strength=strength, fbx=fbx),
                                            read_timeout_seconds=timedelta(seconds=960))
            if result.isError:
                raise RuntimeError(str(result.content))
            data = result.structuredContent
    folder = Path(data["run_dir"]).resolve()
    assert folder.parent == runs.resolve() and folder not in before and re.fullmatch("[0-9a-f]{32}", folder.name)
    assert data["ok"] and json.loads((folder/"result.json").read_bytes()) == data
    assert data["inputs_sha256"] == source == dict(glb=sha(input), eyes=sha(eyes))
    assert len(data["files"]) == (7 if fbx else 2)
    assert data["sha256"] == {p:sha(folder/p) for p in data["files"]}
    report = json.loads((folder/"game/normals.json").read_bytes())
    assert report["strength"] == strength and report["guard_changes"] == 0
    old, new = input.read_bytes(), (folder/"game/Aoi.glb").read_bytes()
    a, b = report["face_normal_byte_range"]
    assert old[:a] == new[:a] and old[b:] == new[b:] and old[a:b] != new[a:b]
    if fbx:
        audit = json.loads((folder/"ue/normals_fbx.json").read_bytes())
        assert audit["fbx_sha256"] == data["sha256"]["ue/Aoi.fbx"]
        assert all(audit[k]["all_face_error_deg"]["max"] < 1 for k in ["fbx_encoded", "blender_reimport"])
    else:
        assert not (folder/"ue").exists()
    return dict(server=greeting.serverInfo.name, protocol=greeting.protocolVersion,
                invalid_args_rejected=len(invalid), bytes_outside_face_normals_identical=True,
                rehashed=True, **data)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for field in ("input", "eyes", "kit", "runs", "blender"):
        parser.add_argument("--" + field, type=Path, required=field != "blender")
    parser.add_argument("--strength", type=float, default=1.0)
    parser.add_argument("--fbx", action="store_true")
    print(json.dumps(asyncio.run(test(**vars(parser.parse_args()))), indent=2))

