"""Capture identical MToon portraits with the AoiLab camera module. Requires Pillow."""
import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import time
import uuid

from PIL import Image

VIEWS = {
    # yaw, mood, blink. Positive yaw places the camera on the -Y axis.
    'front':    (0, 0, 0),
    'profile':  (-90, 0, 0),
    'opposite': (90, 0, 0),
    'oblique':  (45, 0, 0),
    'half':     (0, 0, .5),
    'joy':      (0, 1, 0),
}
FLAGS = ['-game', '-windowed', '-ForceRes', '-d3d11', '-NoVSync', '-NoScreenMessages',
         '-unattended', '-nop4', '-nosound', '-nosplash', '-noanalytics', '-NoLiveCoding',
         '-NoCrashDialog', '-NoSourceControl', '-ddc=InstalledNoZenLocalFallback']


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def command(exe, project, logfile, token, view, width, height, span):
    yaw, mood, blink = VIEWS[view]
    return [str(exe), str(project), *FLAGS, f'-ResX={width}', f'-ResY={height}',
            f'-abslog={logfile}', '-AoiPose', f'-AoiId={token}', '-AoiToon=1',
            '-AoiLight=0', '-AoiGain=0.925', '-AoiLux=6', '-AoiFollow=0',
            f'-AoiYaw={yaw}', '-AoiPitch=0', f'-AoiSpan={span:.4f}',
            f'-AoiMood={mood}', '-AoiWeight=1', '-AoiVoice=0', '-AoiStrength=1',
            f'-AoiBlinkR={blink}', f'-AoiBlinkL={blink}']


def verify_log(text, token, view, span):
    expected = (VIEWS[view][0], 0, span)
    camera = re.search(r'AOI_POSE_CAMERA yaw=([-0-9.]+) pitch=([-0-9.]+) span=([-0-9.]+)', text)
    if not camera:
        raise RuntimeError('No measured camera. Use a camera-enabled UnrealEditor-AoiLab.dll in both working copies.')
    actual = tuple(map(float, camera.groups()))
    if any(abs(x-y) > .00011 for x, y in zip(expected, actual)):
        raise RuntimeError(f'Camera mismatch {actual}, requested {expected}')
    if 'AOI_STYLE MToon' not in text or '_FRAME eyes ' not in text:
        raise RuntimeError('MToon or calibrated face not confirmed')
    for error in ['AOI_MISSING_TOON', 'AOI_BIND_FAILED', '_NO_FRAME', 'Failed to compile Material']:
        if error in text:
            raise RuntimeError(error)
    weight = re.search(r'AOI_MORPH_SHOT '+token+r' ([^\r\n]+)', text)
    if 'AOI_MORPH enabled=1' in text and not weight:
        raise RuntimeError('Missing morph readback')
    if weight and view == 'half' and not all(x in weight[1] for x in ('Blink_R=0.5000', 'Blink_L=0.5000')):
        raise RuntimeError('Half blink not confirmed: '+weight[1])
    if weight and view == 'joy' and 'Joy=1.0000' not in weight[1]:
        raise RuntimeError('Smile not confirmed: '+weight[1])
    return dict(yaw=actual[0], pitch=actual[1], span=actual[2],
                weights=weight[1] if weight else None,
                frame=next(line.split('_FRAME eyes ',1)[1] for line in text.splitlines() if '_FRAME eyes ' in line))


def run_one(record, exe, project, dest, view, args):
    token = uuid.uuid4().hex
    logfile = dest/'logs'/(view+'.log')
    target = dest/(view+'.png')
    saved = project.parent/'Saved/Poses'/(token+'.png')
    cmd = command(exe, project, logfile, token, view, args.width, args.height, args.span)
    if args.dry_run:
        print(subprocess.list2cmdline(cmd))
        return
    if saved.exists() or target.exists() or logfile.exists():
        raise FileExistsError(f'Existing capture for {view}. Choose a fresh output directory.')
    print(f'{dest.name} / {view}', flush=True)
    start = time.perf_counter()
    options = {}
    if os.name == 'nt':
        info = subprocess.STARTUPINFO()
        info.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        info.wShowWindow = subprocess.SW_HIDE
        options = dict(startupinfo=info, creationflags=subprocess.CREATE_NO_WINDOW)
    rec = record['frames'][view] = dict(token=token, argv=cmd, state='running')
    with (dest/'logs'/(view+'.txt')).open('xb') as log:
        subprocess.run(cmd, cwd=project.parent, stdin=subprocess.DEVNULL, stdout=log,
                       stderr=subprocess.STDOUT, timeout=args.timeout, check=True, **options)
    rec.update(verify_log(logfile.read_text(encoding='utf8', errors='replace'), token, view, args.span))
    with Image.open(saved, formats=['PNG']) as picture:
        if picture.size != (args.width, args.height):
            raise RuntimeError(f'Unexpected viewport {picture.size}')
        picture.verify()
    shutil.copyfile(saved, target)
    rec.update(state='ok', sha256=digest(target), seconds=round(time.perf_counter()-start, 3))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--baseline', type=Path, help='Baseline AoiLab.uproject')
    p.add_argument('--candidate', type=Path, help='Candidate AoiLab.uproject')
    p.add_argument('--out', type=Path, required=True, help='New output root')
    p.add_argument('--engine', type=Path, default=Path(os.getenv('UE_ROOT', 'D:/UE_5.8')))
    p.add_argument('--width', '--size', dest='width', type=int, default=1920)
    p.add_argument('--height', type=int, help='Default is 5/8 of width')
    p.add_argument('--span', type=float, default=23.0)
    p.add_argument('--only', nargs='+', choices=VIEWS, default=list(VIEWS))
    p.add_argument('--timeout', type=int, default=600)
    p.add_argument('--dry-run', action='store_true', help='Print commands only. Do not write files or start UE.')
    args = p.parse_args()
    if args.height is None:
        args.height = round(args.width*5/8)
    if not args.baseline and not args.candidate:
        p.error('Supply --baseline and/or --candidate')
    if not math.isfinite(args.span) or not 14 <= args.span <= 160 or min(args.width,args.height,args.timeout)<1:
        p.error('Use a span in [14, 160] and positive dimensions and timeout')
    out = args.out.resolve()
    exe = args.engine.resolve()/'Engine/Binaries/Win64/UnrealEditor-Cmd.exe'
    jobs = {}
    for tag, project in [('baseline',args.baseline),('candidate',args.candidate)]:
        if not project:
            continue
        project = project.resolve()
        if project.is_dir():
            project = project/'AoiLab.uproject'
        if not args.dry_run and (not exe.is_file() or not project.is_file() or (out/tag).exists()):
            p.error(f'Check engine, project and new output path for {tag}')
        jobs[tag] = project
    records = {}
    for tag, project in jobs.items():
        dest = out/tag
        record = records[tag] = dict(project=str(project), size=[args.width,args.height], frames={})
        if not args.dry_run:
            record['camera_dll_sha256'] = digest(project.parent/'Binaries/Win64/UnrealEditor-AoiLab.dll')
            (dest/'logs').mkdir(parents=True)
        for view in dict.fromkeys(args.only):
            try:
                run_one(record, exe, project, dest, view, args)
            finally:
                if not args.dry_run:
                    (dest/'capture.json').write_text(json.dumps(record, indent=2, ensure_ascii=False), encoding='utf8')
    if not args.dry_run and len(records)==2:
        left, right = records.values()
        for view in args.only:
            if left['frames'][view]['frame'] != right['frames'][view]['frame']:
                raise RuntimeError('The two projects have different face calibration. Check the camera calibration log entries.')


if __name__ == '__main__':
    main()
