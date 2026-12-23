"""Pack neutral artwork and the lid curves into one texture for an Unreal Material Custom node."""
from pathlib import Path
import argparse
import hashlib
import json

import numpy as np
from PIL import Image

PAD = 8
DIRECTIONS = ('R', 'L')


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def vector(values):
    return 'float%d(%s)' % (len(values), ', '.join(f'{float(v):.9f}' for v in values))


def encode_pair(a, b):
    """Two unsigned 16-bit values, linear reconstruction across bilinear samples."""
    packed = np.round(np.clip(np.stack((a, b), axis=1), 0, 1) * 65535).astype(np.uint16)
    return np.stack([packed[:, 0] >> 8, packed[:, 0] & 255,
                     packed[:, 1] >> 8, np.maximum(1, packed[:, 1] & 255)], axis=1).astype(np.uint8)


def contours(eye, xs, origin, units):
    """Sample top(), lower(), closed() and the fold displacement in eye_layers.eye."""
    sign, span = eye['direction'], eye['span']
    h = eye['height']
    y = lambda x: np.polyval(eye['top'], x)
    u = (xs - eye['origin']) * sign / span
    a = 1.068
    t = np.clip(u, 0, a)
    z = t / a
    outline = np.asarray(eye['outline'], dtype=float)
    low = np.quantile(outline[:, 1], .975)
    bottom = outline[:, 1] > low - .048 * h
    m = np.clip(np.median((outline[bottom, 0] - eye['origin']) * sign / span), .43, .68)
    upper = y(np.maximum(0, u)) + .052 * h * np.clip(1 - u / .42, 0, 1)**2
    v = np.where(t < m, 1 - np.maximum(0, 1 - t/m)**2.75,
                 1 - np.maximum(0, (t-m)/(a-m))**2.9)
    edge = np.where(t < m, y(0)+.052*h, y(a))
    lower = edge + (low-edge) * np.maximum(0, v)**np.where(t < m, .54, .55)
    closed = y(0) * (1-z) + y(a) * z + h * (.132 + .175 * np.sin(z*np.pi))
    fold = .52*(closed-y(t)) + .2*(eye.get('fold') or 0)*(.72+.194*np.sin(t*np.pi))
    return (encode_pair((upper-origin)/units, (lower-origin)/units),
            encode_pair((closed-origin)/units, .5 + fold/units))


def read_runtime(runtime, view):
    """Texture viewBox units. x may run from outer to inner or in screen order."""
    values = np.array([runtime[k] for k in ('x', 'upper', 'lower', 'closed', 'fold_delta')], dtype=float)
    if values.ndim != 2 or values.shape[1] < 2 or not np.isfinite(values).all():
        raise ValueError('Expected five finite, equally sized runtime sample arrays')
    if values[0, -1] < values[0, 0]:
        values = values[:, ::-1]
    if not np.all(np.diff(values[0]) > 0):
        raise ValueError('Lid x samples must be strictly monotonic')
    if np.min(values[1:4]) < view[1] or np.max(values[1:4]) > view[1]+view[3]:
        raise ValueError('Lid curves exceed the viewBox')
    if np.max(np.abs(values[4])) > .5*view[3]:
        raise ValueError('Fold displacement cannot be encoded')
    return values


def tracked_contours(values, xs, origin, units):
    """Sample the same anchors used by eye_layers.eye for the aperture and both lash layers."""
    x = values[0]
    upper, lower, closed, fold = (np.interp(xs, x, v) for v in values[1:])
    return (encode_pair((upper-origin)/units, (lower-origin)/units),
            encode_pair((closed-origin)/units, .5 + fold/units))


def premultiply(image):
    data = np.asarray(image, dtype=np.uint16).copy()
    data[:, :, :3] = (data[:, :, :3] * data[:, :, 3:] + 127) // 255
    # Reserve 0 to prevent PNG importers from filling invisible RGB texels.
    data[:, :, 3] = 1 + (data[:, :, 3]*254+127) // 255
    return Image.fromarray(data.astype(np.uint8))


def build(source, target):
    src, dest = Path(source), Path(target)
    dest.mkdir(parents=True, exist_ok=True)
    folder = src / 'layers'
    manifest = json.loads((folder / 'manifest.json').read_text(encoding='utf-8-sig'))
    data = json.loads((src / 'parameters.json').read_text(encoding='utf-8-sig'))
    size = np.array(manifest['canvas_px'], dtype=int)
    view = np.array(manifest['viewBox'], dtype=float)
    scale = size / view[2:]
    if any(manifest['gaze']) or any(e['blink'] for e in manifest['eyes'].values()):
        raise ValueError('Expected neutral eye layers.')
    tiles = {}
    footprints = {}
    hashes = {}
    tracks = {}
    visible = set()

    def fetch(name):
        path = (folder / manifest['files'][name]).resolve()
        if path.parent != folder.resolve() or path.suffix.lower() != '.png':
            raise ValueError('Invalid layer filename.')
        hashes[name] = sha(path)
        with Image.open(path) as image:
            if image.size != tuple(size) or image.mode != 'RGBA':
                raise ValueError('Expected full-size RGBA ' + name)
            return image.copy()

    for key in DIRECTIONS:
        eye = manifest['eyes'][key]
        if 'runtime' in eye:
            tracks[key] = read_runtime(eye['runtime'], view)
        moving = eye['moving']
        if eye['clip'] != moving:
            raise ValueError('Expected lid shadow behind the moving iris.')
        mapping = {
            'white': [key + '_sclera', key + '_lid_shadow'],
            'iris': moving,
            'upper': [key + '_upper_lash'],
            'lower': [key + '_lower_lash'],
            'crease': [key + '_crease'],
            'brow': [key + '_brow'],
        }
        for name, layers in mapping.items():
            canvas = fetch(layers[0])
            for layer in layers[1:]:
                canvas.alpha_composite(fetch(layer))
            if name == 'white':
                canvas.putalpha(fetch(eye['mask']).getchannel('A'))
            bounds = canvas.getbbox()
            if bounds:
                visible.add(key+'_'+name)
            else:
                bounds = (0, 0, 1, 1)
            piece = canvas.crop(bounds)
            tile = key + '_' + name
            footprints[tile] = tuple(bounds[:2]) + piece.size
            tiles[tile] = premultiply(piece)

    # Use full resolution. Pack cutouts in shelves, with controls beside the two creases.
    upper = sorted(['R_upper', 'L_upper'], key=lambda k: -tiles[k].height)
    rows = [['R_white', 'L_white', 'R_iris', 'L_iris'], ['R_lower', 'L_lower', upper[0]],
            [upper[1], 'R_brow', 'L_brow'], ['R_crease', 'L_crease']]
    # Retain the original packing for ordinary layers. A fitted lash can
    # extend past either lid corner, so include its *entire* painted support.
    intervals = {}
    for key in DIRECTIONS:
        left, _, w, _ = footprints[key+'_upper']
        right = left + w
        if key in tracks:
            limits = (tracks[key][0,[0,-1]] - view[0])*scale[0]
            left, right = int(np.floor(limits[0])), int(np.ceil(limits[1]))
            for suffix in ('white', 'upper', 'lower', 'crease'):
                name = key+'_'+suffix
                if name in visible:
                    x, _, tile_w, _ = footprints[name]
                    left, right = min(left, x), max(right, x+tile_w)
        intervals[key] = (left-64, right+64)
    curve_width = max(b-a for a,b in intervals.values())
    curve_width = (curve_width + 31) // 32 * 32
    xy, cursor = {}, 0
    width = 0
    for row in rows:
        col = 0
        for name in row:
            xy[name] = (col + PAD, cursor + PAD)
            col += tiles[name].width + PAD*2
        width = max(width, col)
        last = cursor
        cursor += max(tiles[name].height for name in row) + PAD*2
    width = max(2048, width, col+curve_width+PAD*2)
    dim = (int(np.ceil(width/128)*128), int(np.ceil(max(cursor,last+48)/64)*64))
    atlas = Image.new('RGBA', dim, (0,0,0,1))
    for key, image in tiles.items():
        atlas.paste(image, xy[key])

    metadata = dict(alpha_storage='art A = 1..255, premultiplied with original opacity', source_sha256=sha(src/'parameters.json'), manifest_sha256=sha(folder/'manifest.json'),
                    layers_sha256=hashes, canvas_px=size.tolist(), viewBox=view.tolist(), atlas_px=dim,
                    gaze_radii=[.48, .30], sampler='EyeAtlas', premultiplied_srgb=True,
                    crops=footprints, origins=xy, curve_width=curve_width, eyes={})
    constants = dict(SIZE=vector(dim), CANVAS=vector(size), BOX=vector(view), SCALE=vector(scale))
    default_rules = ('u > -0.24 && u < 1.135', 'u / 1.068', 'width_px * max(0.0,-u)')
    rules = {}
    for i, key in enumerate(DIRECTIONS):
        params = data['eyes'][i].copy()
        brow = data['brows'][i]
        x0, x1 = intervals[key]
        xs = (x0 + np.arange(curve_width) + .5) / scale[0] + view[0]
        if key in tracks:
            runtime = manifest['eyes'][key]['runtime']
            for field in ('origin','span','height','direction'):
                if field in runtime:
                    params[field] = float(runtime[field])
            if not (params['span'] > 0 and params['height'] > 0 and params['direction'] in (-1,1)):
                raise ValueError('Invalid runtime eye frame')
            strips = tracked_contours(tracks[key], xs, view[1], view[3])
            # The artist's upper and closed anchors already include the wing.
            rules[key] = (f'px.x >= {x0}.0 && px.x < {x1}.0', 'u', '0.0')
        else:
            strips = contours(params, xs, view[1], view[3])
            rules[key] = default_rules
        tx, ty = col + PAD, last + PAD+16*i
        for j, strip in enumerate(strips):
            atlas.paste(Image.fromarray(np.repeat(strip[None, :, :], 4, axis=0)), (tx, ty+4*j))
        constants[key+'_CURVE'] = vector([x0, tx, ty+2, curve_width])
        constants[key+'_EYE'] = vector([params['origin'], params['span'], params['direction'], params['height']])
        constants[key+'_BROW'] = vector([brow['mid'], brow['span']])
        constants[key+'_RADIUS'] = f"{manifest['eyes'][key]['radius']:.9f}"
        metadata['eyes'][key] = dict(curve_data=constants[key+'_CURVE'], eye=constants[key+'_EYE'],
                                     brow=constants[key+'_BROW'])
        if key in tracks:
            metadata['eyes'][key]['track'] = dict(samples=tracks[key].shape[1],
                x_bounds=tracks[key][0,[0,-1]].tolist(), draw_px=[x0,x1])
        for name in ('white', 'iris', 'upper', 'lower', 'crease', 'brow'):
            tile = key+'_'+name
            constants[tile+'_RECT'] = vector(footprints[tile])
            constants[tile+'_XY'] = vector(xy[tile])
    for token,r,l in zip(('EYE_TEST','ARC_U','WING'),rules['R'],rules['L']):
        constants[token] = r if r == l else f'(r ? ({r}) : ({l}))'
    split = .5 * (data['eyes'][0]['center'][0] + data['eyes'][1]['center'][0])
    constants['SPLIT'] = f'{split:.9f}'
    # The blank gap between the brows and the moving eyelids is allowed to change.
    roots = [np.array(footprints[t]) for t in tiles]
    margin = np.max([e['height'] for e in data['eyes']]) * scale
    lo = np.min([r[:2] for r in roots], axis=0) - margin * [.22, .55]
    hi = np.max([r[:2] + r[2:] for r in roots], axis=0) + margin * [.22, .19]
    constants['REGION'] = vector([*lo, *hi])
    template = Path(__file__).with_name('eyes.hlsl.in').read_text(encoding='utf-8')
    for key, value in constants.items():
        template = template.replace('@'+key+'@', value)
    if '@' in template:
        raise ValueError('Unsubstituted shader constant.')

    (dest/'eyes.hlsl').write_text(template, encoding='utf-8', newline='\n')
    atlas.save(dest/'eyes.png')
    metadata['sha256'] = {p:sha(dest/p) for p in ('eyes.png','eyes.hlsl')}
    (dest/'eyes.json').write_text(json.dumps(metadata,indent=2)+'\n', encoding='utf-8')
    return metadata


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source',type=Path)
    parser.add_argument('target',type=Path)
    args=parser.parse_args()
    record = build(args.source,args.target)
    print(json.dumps(dict(atlas=record['atlas_px'],sha256=record['sha256'])))

