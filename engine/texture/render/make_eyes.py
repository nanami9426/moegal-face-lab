"""Build a separate, self-contained Blender eye preview from the exported RGBA artwork."""
from pathlib import Path
import argparse
import hashlib
import json
import shutil
import subprocess
import tempfile

from statistics import mean
from PIL import Image, ImageChops


def atlas(folder, cache):
    root = folder / 'layers'
    metadata = json.loads((root / 'manifest.json').read_text(encoding='utf-8-sig'))
    size = tuple(metadata['canvas_px'])
    order = metadata['order']
    eyes = metadata['eyes']
    if len(eyes) != 2 or any(float(e.get('blink', 0)) for e in eyes.values()):
        raise ValueError('Expected an open two-eye neutral manifest.')
    if any(float(v) for v in metadata.get('gaze', ())):
        raise ValueError('Expected the original neutral iris position.')

    def load(layer):
        path = (root / metadata['files'][layer]).resolve()
        if path.parent != root.resolve() or path.suffix.lower() != '.png':
            raise ValueError('Layers must be local PNG files')
        with Image.open(path) as file:
            if file.size != size:
                raise ValueError('Layer size mismatch on ' + layer)
            return file.convert('RGBA')

    with Image.open(folder / 'Skin.png') as skin:
        back = skin.convert('RGB').resize(size, Image.Resampling.BILINEAR)
    moving = Image.new('RGBA', size)
    field = Image.new('RGBA', size)
    occluders = Image.new('RGBA', size)
    for key, eye in eyes.items():
        names = eye['moving']
        start = order.index(names[0])
        if not names or order[start:start+len(names)] != names or not set(names) <= set(eye['clip']):
            raise ValueError('Noncontiguous moving layers for ' + key)
        mask = load(eye['mask']).getchannel('A')
        box = mask.getbbox()
        if not box:
            raise ValueError('Empty eye aperture')
        # RGB is the stationary backing visible where the iris moves away.
        patch = back.crop(box).convert('RGBA')
        for name in order[:start]:
            if name.startswith(key + '_'):
                patch.alpha_composite(load(name).crop(box))
        # Alpha expresses light passing through the static foreground.
        # The manifest may place the lid shade either in front of or behind the iris.
        front = Image.new('RGBA', patch.size)
        for name in order[start+len(names):]:
            if name.startswith(key + '_') or not name.startswith(('L_', 'R_')):
                front.alpha_composite(load(name).crop(box))
        patch.putalpha(mask.crop(box))
        fore = front.split()
        light = ImageChops.invert(fore[3])
        emission = [ImageChops.multiply(c, fore[3]) for c in fore[:3]]
        occluders.paste(Image.merge('RGBA', (*emission, light)), box[:2])
        field.paste(patch, box[:2])
        for name in names:
            moving.alpha_composite(load(name))
    # Store premultiplied RGB in the same sRGB component space used for the authored source-over layers.
    channels = moving.split()
    rgb = [ImageChops.multiply(c, channels[3]) for c in channels[:3]]
    Image.merge('RGBA', (*rgb, channels[3])).save(cache / 'Iris.png')
    field.save(cache / 'Aperture.png')
    occluders.save(cache / 'Foreground.png')
    radius = float(mean(eye['radius'] for eye in eyes.values()))
    data = {'canvas': size, 'radius': radius,
            'limit_uv': [radius * .48 / metadata['viewBox'][2], radius * .30 / metadata['viewBox'][3]],
            'order': order, 'moving': {k: v['moving'] for k, v in eyes.items()},
            'face_sha256': hashlib.sha256((folder / 'Face.png').read_bytes()).hexdigest(),
            'directions': 'positive X = screen right at front, positive Y = up',
            'manifest_sha256': hashlib.sha256((root / 'manifest.json').read_bytes()).hexdigest()}
    (cache / 'data.json').write_text(json.dumps(data, indent=2), encoding='utf-8')


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('scene', type=Path)
    ap.add_argument('artwork', type=Path)
    ap.add_argument('output', type=Path)
    ap.add_argument('--blender', default=shutil.which('blender') or 'blender')
    ap.add_argument('--review', action='store_true')
    args = ap.parse_args()
    target = args.output.resolve()
    if args.scene.resolve() == (target / 'Eyes.blend').resolve():
        ap.error('Source and destination must differ.')
    target.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory(dir=target, prefix='atlas-') as temp:
        atlas(args.artwork.resolve(), Path(temp))
        command = [args.blender, '-b', '--factory-startup', '--disable-autoexec', '--python-exit-code',
                   '1', '-t', '8', str(args.scene.resolve()), '-P', str(Path(__file__).with_name('shader.py').resolve()),
                   '--', temp, str(target)]
        subprocess.run(command + (['--review'] if args.review else []), check=True)


if __name__ == '__main__':
    main()

