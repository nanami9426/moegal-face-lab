"""Rebuild the six UE material inputs from one texture export, without starting Unreal."""
from __future__ import annotations

import argparse
import hashlib
import json
from importlib.metadata import version
from pathlib import Path
import platform
import re
import shutil
import sys
import tempfile
import time

sys.dont_write_bytecode = True
from generators import base, eyes, mouth

HERE = Path(__file__).resolve().parent
TARGETS = ('T_Eyes.png','T_Skin.png','T_Body.png','eyes.hlsl','eyes.json','mouth.hlsl')
STATIC = ('Base.png','Skin.png','Face.png','parameters.json','layers/manifest.json')


def sha(path: Path) -> str:
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def local(raw) -> Path:
    path = Path(raw).expanduser()
    if str(path).startswith(('\\\\','//')):
        raise ValueError('Only local paths are supported')
    result = path.resolve()
    if str(result).startswith(('\\\\','//')):
        raise ValueError('Only local paths are supported')
    return result


def checked_file(source: Path, name: str) -> Path:
    path = source / name
    if not path.is_relative_to(source) or path.resolve() != path or not path.is_file() or not path.stat().st_size:
        raise ValueError('Missing, empty or redirected texture input: ' + name)
    return path


def inputs(source: Path) -> list[str]:
    if source.resolve() != source or not source.is_dir():
        raise ValueError('The configured texture directory is unavailable')
    names = list(STATIC)
    for name in names:
        checked_file(source, name)
    meta = json.loads((source / 'layers/manifest.json').read_text(encoding='utf-8-sig'))
    if not isinstance(meta.get('files'), dict) or not meta['files']:
        raise ValueError('No texture PNG layers')
    for key, filename in sorted(meta['files'].items()):
        if not re.fullmatch('[A-Za-z0-9_]+', key) or filename != key + '.png':
            raise ValueError('Use the original texture layer filenames')
        relative = 'layers/' + filename
        checked_file(source, relative)
        names.append(relative)
    mandatory = [k + '_' + s for k in ('R','L') for s in
                 ('sclera','mask','lid_shadow','lower_lash','upper_lash','crease','brow')]
    for side in ('R','L'):
        mandatory.extend(meta['eyes'][side]['moving'])
    if set(mandatory + meta['order']).difference(meta['files']):
        raise ValueError('Incomplete texture layer manifest')
    return names


def verify_destination(source: Path, dest: Path) -> None:
    if dest.resolve() != dest or dest.is_relative_to(source):
        raise ValueError('Use a separate, non-redirected output path outside the texture input')
    if dest.exists() and not dest.is_dir():
        raise ValueError('Expected an output directory')


def build(source: Path, run: Path) -> dict:
    start = time.perf_counter()
    verify_destination(source, run)
    names = inputs(source)
    fingerprints = {name: sha(source/name) for name in names}
    # Keep the packaged scripts in place and refuse to replace existing results.
    run.mkdir(parents=True, exist_ok=True)
    if any((run/p).exists() for p in ('ueinputs', 'build.json')):
        raise FileExistsError('Choose a directory without ueinputs/ or build.json')
    verify_destination(source, run)
    with tempfile.TemporaryDirectory(dir=run, prefix='staging-') as cache:
        dest = Path(cache) / 'ueinputs'
        dest.mkdir()
        eye = eyes.build(source, dest)
        paint = base.build(source, dest)
        (dest/'mouth.hlsl').write_bytes(mouth.hlsl(source/'parameters.json').encode('utf-8'))
        shutil.copyfile(source/'Base.png',dest/'T_Body.png')
        (dest/'eyes.png').rename(dest/'T_Eyes.png')
        (dest/'skin.png').rename(dest/'T_Skin.png')
        # Preserve the original Windows metadata byte representation on other platforms too.
        manifest = dest/'eyes.json'
        manifest.write_bytes(manifest.read_bytes().replace(b'\r\n', b'\n').replace(b'\n', b'\r\n'))
        hashes = {name: sha(dest/name) for name in TARGETS}
        if hashes['T_Eyes.png'] != eye['sha256']['eyes.png'] or hashes['T_Body.png'] != fingerprints['Base.png']:
            raise RuntimeError('Texture integrity verification failed')
        if any(sha(source/name) != digest for name, digest in fingerprints.items()):
            raise RuntimeError('Texture input changed during the build')
        if eye['source_sha256'] != fingerprints['parameters.json'] or eye['manifest_sha256'] != fingerprints['layers/manifest.json']:
            raise RuntimeError('Eye metadata refers to another run')
        if any(fingerprints['layers/'+name+'.png'] != digest for name,digest in eye['layers_sha256'].items()):
            raise RuntimeError('Eye artwork does not match this source')
        attach = json.loads((source/'attach.json').read_bytes()) if (source/'attach.json').is_file() else {}
        params = json.loads((source/'parameters.json').read_bytes())
        fitted = dict(
            mouth=params['mouth'], brows=params['brows'],
            eyes=[{k:e[k] for k in ('center','rad','span','height','direction','lash','pupil_rgb','bands')} for e in params['eyes']])
        code = {p.name:sha(p) for p in sorted((HERE/'generators').iterdir()) if p.is_file()}
        info = dict(
            schema='Aoi.ueinputs/1', files=['ueinputs/'+name for name in TARGETS],
            sha256=hashes, measured=fitted, code_sha256=code, input_glb_sha256=attach.get('input_sha256'),
            source_sha256=fingerprints, static_layers=paint['static_layers'], atlas_px=eye['atlas_px'],
            versions={'python':platform.python_version(), 'numpy':version('numpy'), 'Pillow':version('Pillow')},
            elapsed_seconds=round(time.perf_counter()-start,3),
        )
        verify_destination(source, run)
        dest.rename(run/'ueinputs')
    with (run/'build.json').open('x', encoding='utf-8', newline='\n') as out:
        json.dump(info,out,indent=2,ensure_ascii=True)
        out.write('\n')
    return dict(run_dir=str(run), result_json=str(run/'build.json'), **{
        name: info[name] for name in ('files','atlas_px','sha256','elapsed_seconds')})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--texture',type=local,required=True)
    parser.add_argument('--out',type=local,required=True,help='A new run directory. Existing runs are never replaced.')
    args=parser.parse_args()
    info=build(args.texture,args.out)
    print(json.dumps(info,indent=2,ensure_ascii=True))
    return 0


if __name__ == '__main__':
    sys.exit(main())
