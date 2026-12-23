"""One fixed local UE project, two stdio MCP tools, one process at a time."""
import argparse
import asyncio
import base64
from dataclasses import dataclass
import hashlib
from io import BytesIO
import json
import math
from pathlib import Path
import subprocess
import sys
import time
import uuid

from mcp.server.lowlevel import Server
from mcp.server.stdio import stdio_server
from mcp.types import ImageContent, TextContent, Tool, ToolAnnotations
from PIL import Image, ImageChops

MOODS = ["Neutral", "Joy", "Angry", "Sad", "Surprise", "Wink"]
VOICES = ["Rest", "A", "I", "U", "E", "O"]
TOOL = "aoi_render_pose"
COMPARE = "aoi_compare_pose"
MODES = ["custom", "mtoon"]
TIMEOUT = 600
FRAME = (1280, 800)
FLAGS = [
    "-game", "-windowed", "-ResX=1280", "-ResY=800", "-ForceRes", "-d3d11",
    "-NoVSync", "-NoScreenMessages", "-unattended", "-nop4", "-nosound",
    "-nosplash", "-noanalytics", "-NoLiveCoding", "-NoCrashDialog",
    "-NoSourceControl", "-ddc=InstalledNoZenLocalFallback",
]


def number(description, default=0.0, minimum=0.0, maximum=1.0):
    return dict(type="number", minimum=minimum, maximum=maximum,
                default=default, description=description)


FIELDS = {
    "mode": dict(type="string", enum=MODES, default="custom",
                 description="Select the project's custom or MToon shading"),
    "light": number("Light azimuth in degrees", 0, 0, 360),
    "mood": dict(type="string", enum=MOODS, default="Neutral"),
    "voice": dict(type="string", enum=VOICES, default="Rest"),
    "weight": number("Expression weight", 1.0),
    "strength": number("Vowel strength", 1.0),
    "blink_r": number("Additional blink of the character's right eye"),
    "blink_l": number("Additional blink of the character's left eye"),
    "happy_eyes": number("Morph projects only. Smiling eyelids, 0 to 1. Jaw preview takes priority."),
    "jaw_open": number("Morph projects only. Open the jaw, 0 to 1. Use voice Rest to preview."),
    "tongue_up": number("Morph projects only. Raise the tongue and open the jaw, 0 to 1. Use voice Rest."),
    "iris_scale": number("Morph projects only. -1 shrinks the iris, 0 is neutral, +1 enlarges it.", 0.0, -1.0, 1.0),
    "yaw": number("Camera horizontal angle in degrees. Use -90 or +90 for a strict profile.", 0, -90, 90),
    "span": number("Camera framing span. 34 is the default, 23 gives a close portrait.", 34, 14, 160),
    "pitch": number("Camera elevation in degrees", 0, -45, 45),
    "follow": dict(type="boolean", default=True, description="Enable gaze following"),
}
SCHEMA = dict(type="object", properties=FIELDS, additionalProperties=False)


COMPARE_SCHEMA = dict(type="object", additionalProperties=False,
                      properties={k: v for k, v in FIELDS.items() if k != "mode"})


def pose_values(arguments):
    if not isinstance(arguments, dict) or set(arguments).difference(FIELDS):
        raise ValueError("Unknown pose argument")
    values = {k: arguments.get(k, spec["default"]) for k, spec in FIELDS.items()}
    for key, value in values.items():
        spec = FIELDS[key]
        if spec["type"] == "number":
            if (type(value) not in (int, float)
                    or not spec["minimum"] <= value <= spec["maximum"]
                    or not math.isfinite(value)):
                raise ValueError("Invalid numeric value for " + key)
        elif spec["type"] == "boolean":
            if type(value) is not bool:
                raise ValueError("follow must be boolean")
        elif value not in spec["enum"]:
            raise ValueError("Invalid choice for " + key)
    return values


def absolute_local(value):
    path = Path(value)
    if not path.is_absolute() or str(path).startswith(("\\\\", "//")):
        raise ValueError("Expected an absolute local path")
    resolved = path.resolve()
    if str(resolved).startswith(("\\\\", "//")):
        raise ValueError("Use a local drive")
    return resolved


@dataclass(frozen=True)
class Config:
    project: Path
    engine: Path
    runs: Path

    @property
    def exe(self):
        return self.engine / "Engine/Binaries/Win64/UnrealEditor-Cmd.exe"

    @property
    def poses(self):
        return self.project.parent / "Saved/Poses"

    def check(self):
        for p in (self.project, self.engine, self.exe, self.runs, self.poses):
            if p.resolve() != p:
                raise ValueError(f"Redirected location: {p}")
        if self.project.name.lower() != "aoilab.uproject" or not self.project.is_file():
            raise ValueError("Provide the installed AoiLab.uproject")
        if not self.exe.is_file():
            raise FileNotFoundError(self.exe)
        if self.runs.exists() and not self.runs.is_dir():
            raise NotADirectoryError(self.runs)


def argv_for(config, output, params, token):
    def decimal(key):
        return f"{params[key]:.8f}".rstrip("0").rstrip(".")

    # Omit neutral controls to preserve the existing material command line.
    preview = [f"-Aoi{flag}={decimal(key)}" for key, flag in (
        ("happy_eyes", "HappyEyes"), ("jaw_open", "JawOpen"),
        ("tongue_up", "TongueUp"), ("iris_scale", "IrisScale"),
    ) if params.get(key, 0) != 0]
    if params.get("span", 34) != 34:
        preview.append(f"-AoiSpan={decimal('span')}")
    return [
        str(config.exe), str(config.project), *FLAGS,
        f"-abslog={output / 'log.txt'}", "-AoiPose",
        f"-AoiMood={MOODS.index(params['mood'])}",
        f"-AoiVoice={VOICES.index(params['voice'])}",
        f"-AoiWeight={decimal('weight')}", f"-AoiStrength={decimal('strength')}",
        f"-AoiBlinkR={decimal('blink_r')}", f"-AoiBlinkL={decimal('blink_l')}",
        f"-AoiYaw={decimal('yaw')}", f"-AoiPitch={decimal('pitch')}",
        f"-AoiFollow={int(params['follow'])}", f"-AoiToon={MODES.index(params['mode'])}",
        f"-AoiLight={decimal('light')}", *preview, f"-AoiId={token}",
    ]


async def run_engine(config, command):
    info = subprocess.STARTUPINFO()
    info.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    info.wShowWindow = subprocess.SW_HIDE
    child = await asyncio.create_subprocess_exec(
        *command, cwd=config.project.parent,
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        creationflags=subprocess.CREATE_NO_WINDOW, startupinfo=info,
    )
    try:
        code = await asyncio.wait_for(child.wait(), timeout=TIMEOUT)
    except (TimeoutError, asyncio.CancelledError) as err:
        if child.returncode is None:
            try:
                child.kill()
            except ProcessLookupError:
                pass
            await child.wait()
        if isinstance(err, TimeoutError):
            raise TimeoutError(f"UE exceeded {TIMEOUT} seconds") from err
        raise
    if code:
        raise RuntimeError(f"UnrealEditor-Cmd exited with code {code}")


def json_file(path, value):
    with path.open("x", encoding="utf-8", newline="\n") as handle:
        json.dump(value, handle, indent=2, ensure_ascii=False)
        handle.write("\n")


def collect(source, output):
    if source.resolve() != source or not source.is_file():
        raise FileNotFoundError(f"Missing or redirected UE screenshot: {source}")
    if source.stat().st_size > 16 * 1024 * 1024:
        raise ValueError("Unexpectedly large screenshot")
    raw = source.read_bytes()
    with Image.open(BytesIO(raw), formats=["PNG"]) as image:
        if image.size != FRAME:
            raise ValueError(f"Expected {FRAME} pixels, received {image.size}")
        image.verify()
    with Image.open(BytesIO(raw), formats=["PNG"]) as image:
        thumbnail = image.convert("RGB")
        thumbnail.thumbnail((512, 320), Image.Resampling.LANCZOS)
        thumb = BytesIO()
        thumbnail.save(thumb, format="PNG")
    with (output / "preview.png").open("xb") as dest:
        dest.write(raw)
    return hashlib.sha256(raw).hexdigest(), base64.b64encode(thumb.getvalue()).decode("ascii")


async def render(config, params, pair=None):
    config.check()
    start = time.perf_counter()
    token = uuid.uuid4().hex
    output = config.runs / token if pair is None else pair / params["mode"]
    if output.resolve() != output:
        raise ValueError("Redirected output path")
    source = config.poses / f"{token}.png"
    if source.exists() or source.resolve() != source:
        raise FileExistsError("Pose ID already used")
    output.mkdir(parents=True, exist_ok=False)
    if output.resolve() != output:
        raise ValueError("Redirected output directory")
    command = argv_for(config, output, params, token)
    json_file(output / "request.json", dict(id=token, parameters=params, argv=command))
    result = dict(id=token, parameters=params, log=str(output / "log.txt"),
                  request=str(output / "request.json"), result=str(output / "result.json"))
    try:
        await run_engine(config, command)
        config.check()
        if output.resolve() != output:
            raise ValueError("Redirected output directory")
        digest, thumbnail = collect(source, output)
    except (Exception, asyncio.CancelledError) as error:
        message = str(error) or type(error).__name__
        if output.resolve() == output:
            json_file(output / "result.json", dict(**result, ok=False, error=message,
                      elapsed_seconds=round(time.perf_counter()-start, 3)))
        if isinstance(error, asyncio.CancelledError):
            raise
        raise RuntimeError(f"{message}. Run directory: {output}") from error
    result.update(ok=True, preview=str(output / "preview.png"), sha256=digest,
                  width=FRAME[0], height=FRAME[1], elapsed_seconds=round(time.perf_counter()-start, 3))
    json_file(output / "result.json", result)
    return response(result, thumbnail)


def response(result, thumbnail):
    return [
        TextContent(type="text", text=json.dumps(result, ensure_ascii=False, indent=2)),
        ImageContent(type="image", data=thumbnail, mimeType="image/png"),
    ], result


def write_png(path, picture):
    with path.open("xb") as stream:
        picture.save(stream, format="PNG")
    return hashlib.sha256(path.read_bytes()).hexdigest()


def comparison(output, renders):
    images = []
    for mode in MODES:
        with Image.open(renders[mode]["preview"]) as frame:
            images.append(frame.convert("RGB"))
    pair = Image.new("RGB", (FRAME[0] * 2, FRAME[1]))
    pair.paste(images[0], (0, 0))
    pair.paste(images[1], (FRAME[0], 0))
    delta = ImageChops.difference(*images)
    r, g, b = delta.split()
    levels = ImageChops.lighter(r, ImageChops.lighter(g, b)).histogram()
    count = FRAME[0] * FRAME[1]
    hist = delta.histogram()
    metrics = dict(
        units="absolute 8-bit RGB channel differences over the entire frame",
        pixel_count=count, changed_pixels=count-levels[0],
        changed_fraction=(count-levels[0])/count,
        pixels_with_any_channel_over_8=sum(levels[9:]),
        mean_abs_rgb=sum((i % 256) * n for i, n in enumerate(hist)) / (3 * count),
        max_abs_rgb=max(i for i, n in enumerate(levels) if n),
        changed_bounds_xyxy=list(delta.getbbox()) if delta.getbbox() else None,
    )
    preview = output / "comparison.png"
    diff = output / "difference.png"
    details = dict(preview=str(preview), sha256=write_png(preview, pair),
                   difference=str(diff), difference_sha256=write_png(diff, delta),
                   metrics=metrics, width=pair.width, height=pair.height)
    pair.thumbnail((768, 240), Image.Resampling.LANCZOS)
    thumb = BytesIO()
    pair.save(thumb, format="PNG")
    return details, base64.b64encode(thumb.getvalue()).decode("ascii")


async def compare(config, params):
    config.check()
    start = time.perf_counter()
    output = config.runs / uuid.uuid4().hex
    output.mkdir(parents=True, exist_ok=False)
    if output.resolve() != output:
        raise ValueError("Redirected output directory")
    shared = {k: v for k, v in params.items() if k != "mode"}
    result = dict(id=output.name, parameters=shared, left=MODES[0], right=MODES[1],
                  request=str(output / "request.json"), result=str(output / "result.json"))
    json_file(output / "request.json", result)
    renders = {}
    result["renders"] = renders
    try:
        for mode in MODES:
            _, renders[mode] = await render(config, dict(**shared, mode=mode), output)
        if output.resolve() != output:
            raise ValueError("Redirected output directory")
        details, thumbnail = comparison(output, renders)
    except (Exception, asyncio.CancelledError) as error:
        message = str(error) or type(error).__name__
        if output.resolve() == output:
            json_file(output / "result.json", dict(**result, ok=False, error=message,
                      elapsed_seconds=round(time.perf_counter()-start, 3)))
        if isinstance(error, asyncio.CancelledError):
            raise
        raise RuntimeError(f"{message}. Comparison directory: {output}") from error
    result.update(ok=True, **details, elapsed_seconds=round(time.perf_counter()-start, 3))
    json_file(output / "result.json", result)
    return response(result, thumbnail)


async def serve(config):
    config.check()
    app = Server("aoi-ue-preview")
    queue = asyncio.Lock()

    @app.list_tools()
    async def tools():
        flags = ToolAnnotations(readOnlyHint=False, destructiveHint=False,
                                idempotentHint=False, openWorldHint=False)
        return [
            Tool(name=TOOL, description=(
                "Start the registered local UE game to render a single 1280x800 custom or MToon pose. "
                "Return the saved PNG path and thumbnail. Allow 600 seconds plus queue time."
            ), inputSchema=SCHEMA, annotations=flags),
            Tool(name=COMPARE, description=(
                "Render the same pose, camera and light twice in the registered local UE game. "
                "Return a 2560x800 pair (custom left, MToon right), absolute RGB differences and "
                "full-frame metrics. Allow 1200 seconds plus queue time."
            ), inputSchema=COMPARE_SCHEMA, annotations=flags),
        ]

    @app.call_tool(validate_input=True)
    async def call(name: str, arguments: dict):
        if name not in (TOOL, COMPARE):
            raise ValueError("Unknown tool")
        if name == COMPARE and "mode" in arguments:
            raise ValueError("Comparison always renders both modes")
        params = pose_values(arguments)
        async with queue:
            return await (compare(config, params) if name == COMPARE else render(config, params))

    async with stdio_server() as (read, write):
        await app.run(read, write, app.create_initialization_options())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("project", "engine", "runs"):
        parser.add_argument("--" + arg, type=absolute_local, required=True)
    config = Config(**vars(parser.parse_args()))
    if sys.platform != "win32":
        parser.error("Requires Windows and UE for Win64")
    asyncio.run(serve(config))

