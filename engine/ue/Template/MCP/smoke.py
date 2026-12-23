"""Exercise the UE stdio MCP. Defaults to Angry + A, yaw 20°, custom rendering."""
import argparse
import asyncio
import base64
from datetime import timedelta
import hashlib
from io import BytesIO
import json
from pathlib import Path
import re
import sys

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from PIL import Image, ImageChops


def read(path):
    return json.loads(path.read_text(encoding="utf8"))


def verify_single(project, folder, params, data):
    assert data["ok"] and re.fullmatch("[a-f0-9]{32}", data["id"])
    assert all(data["parameters"][k] == value for k, value in params.items())
    png = Path(data["preview"])
    assert png.resolve() == folder / "preview.png"
    assert Path(data["result"]) == folder / "result.json"
    assert read(folder / "result.json") == data
    request = read(folder / "request.json")
    assert request["parameters"] == data["parameters"]
    assert "-AoiToon=" + str(int(params["mode"] == "mtoon")) in request["argv"]
    light = next(s for s in request["argv"] if s.startswith("-AoiLight="))
    assert abs(float(light.split("=")[1])-params["light"]) < 1e-7
    spans = [float(s.split("=")[1]) for s in request["argv"] if s.startswith("-AoiSpan=")]
    expected_span = params.get("span", 34)
    assert data["parameters"]["span"] == expected_span
    assert (len(spans) == 1 and abs(spans[0]-expected_span) < 1e-7) if expected_span != 34 else not spans
    for key, flag in (("happy_eyes","HappyEyes"), ("jaw_open","JawOpen"),
                      ("tongue_up","TongueUp"), ("iris_scale","IrisScale")):
        expected = params.get(key, 0)
        values = [float(s.split("=")[1]) for s in request["argv"] if s.startswith("-Aoi"+flag+"=")]
        assert data["parameters"][key] == expected
        assert (len(values) == 1 and abs(values[0]-expected) < 1e-7) if expected else not values
    original = project.resolve().parent / "Saved/Poses" / (data["id"] + ".png")
    assert original.read_bytes() == png.read_bytes()
    assert hashlib.sha256(png.read_bytes()).hexdigest() == data["sha256"]
    with Image.open(png) as image:
        assert image.format == "PNG" and image.size == (1280, 800)
        return image.convert("RGB")


def verify_pair(project, folder, params, data):
    assert data["left"] == "custom" and data["right"] == "mtoon"
    assert Path(data["preview"]) == folder / "comparison.png"
    assert Path(data["difference"]) == folder / "difference.png"
    assert read(folder / "result.json") == data
    images, commands = [], []
    for mode in ("custom", "mtoon"):
        record = data["renders"][mode]
        images.append(verify_single(project, folder / mode, dict(**params, mode=mode), record))
        argv = read(folder / mode / "request.json")["argv"]
        commands.append([s for s in argv if not s.startswith(("-abslog=", "-AoiId=", "-AoiToon="))])
    assert commands[0] == commands[1]
    assert data["renders"]["custom"]["id"] != data["renders"]["mtoon"]["id"]
    for key, path in (("sha256", data["preview"]), ("difference_sha256", data["difference"])):
        assert data[key] == hashlib.sha256(Path(path).read_bytes()).hexdigest()
    with Image.open(data["preview"]) as pair:
        assert pair.size == (2560, 800)
        for i, image in enumerate(images):
            assert pair.crop((1280*i, 0, 1280*(i+1), 800)).tobytes() == image.tobytes()
    with Image.open(data["difference"]) as diff:
        assert diff.tobytes() == ImageChops.difference(*images).tobytes()
        assert data["metrics"]["changed_pixels"] == 1280*800 - sum(
            count for count, rgb in diff.getcolors(maxcolors=1280*800) if rgb == (0, 0, 0))
        assert data["metrics"]["mean_abs_rgb"] == sum(diff.tobytes())/(1280*800*3)


async def check(project, engine, runs, mode, compare, **params):
    entry = Path(__file__).resolve().with_name("server.py")
    args = ["-B", "-X", "utf8", str(entry), "--project", str(project),
            "--engine", str(engine), "--runs", str(runs)]
    server = StdioServerParameters(command=sys.executable, args=args)
    name = "aoi_compare_pose" if compare else "aoi_render_pose"
    if not compare:
        params["mode"] = mode
    async with stdio_client(server) as streams:
        async with ClientSession(*streams) as client:
            greeting = await client.initialize()
            listing = (await client.list_tools()).tools
            assert {x.name for x in listing} == {"aoi_render_pose", "aoi_compare_pose"}
            assert all(t.inputSchema["additionalProperties"] is False for t in listing)
            for bad in ({"project":"forbidden"}, {"yaw":91}, {"yaw":-91}, {"span":13}, {"span":161},
                        {"blink_l":-1}, {"follow":"1"},
                        {"mode":"bad"}, {"light":-1}, {"light":361}, {"happy_eyes":-0.01},
                        {"jaw_open":1.01}, {"tongue_up":-0.1}, {"iris_scale":-1.01}, {"iris_scale":1.01}):
                error = await client.call_tool(name, bad)
                assert error.isError, f"Accepted invalid arguments: {bad}"
            response = await client.call_tool(name, params,
                read_timeout_seconds=timedelta(seconds=1320 if compare else 660))
            if response.isError:
                raise RuntimeError(str(response.content))
            data = response.structuredContent
            assert data["ok"] and re.fullmatch("[a-f0-9]{32}", data["id"])
            assert all(data["parameters"][k] == value for k, value in params.items())
            pictures = [item for item in response.content if item.type == "image"]
            assert len(pictures) == 1 and pictures[0].mimeType == "image/png"
            with Image.open(BytesIO(base64.b64decode(pictures[0].data))) as thumb:
                assert thumb.size == ((768, 240) if compare else (512, 320))
                thumb.verify()
    output = runs.resolve() / data["id"]
    (verify_pair if compare else verify_single)(project, output, params, data)
    return dict(protocol=greeting.protocolVersion, server=greeting.serverInfo.name,
                invalid_inputs_rejected=True, exact_png_copy=True, thumbnail_verified=True,
                compared=compare, **data)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("project", "engine", "runs"):
        parser.add_argument("--" + arg, type=Path, required=True)
    choice = parser.add_mutually_exclusive_group()
    choice.add_argument("--compare", action="store_true")
    choice.add_argument("--mode", choices=["custom","mtoon"], default="custom")
    parser.add_argument("--mood", default="Angry")
    parser.add_argument("--voice", default="A")
    parser.add_argument("--yaw", type=float, default=20.0)
    parser.add_argument("--span", type=float, default=34.0)
    parser.add_argument("--pitch", type=float, default=0.0)
    parser.add_argument("--light", type=float, default=0.0)
    parser.add_argument("--weight", type=float, default=1.0)
    parser.add_argument("--strength", type=float, default=1.0)
    parser.add_argument("--blink-r", type=float, default=0.0)
    parser.add_argument("--blink-l", type=float, default=0.0)
    for key in ("happy-eyes", "jaw-open", "tongue-up", "iris-scale"):
        parser.add_argument("--"+key, type=float, default=0.0,
            help="Morph only. "+("-1 to 1" if key=="iris-scale" else "0 to 1")+"; use --voice Rest for oral controls")
    parser.add_argument("--follow", action=argparse.BooleanOptionalAction, default=True)
    print(json.dumps(asyncio.run(check(**vars(parser.parse_args()))), indent=2, ensure_ascii=True))

