"""Bake the stationary face paint only. Leave all driveable parts out."""
import json,sys,hashlib
from pathlib import Path
from PIL import Image
def build(src,out):
    manifest=json.loads((src/'layers/manifest.json').read_text(encoding='utf8'))
    base=Image.open(src/'Skin.png').convert('RGB').resize(tuple(manifest['canvas_px']),Image.Resampling.BILINEAR).convert('RGBA')
    keep=['nose','R_blush','L_blush','beauty_spot']
    for key in manifest['order']:
        if key in keep:
            layer=Image.open(src/'layers'/manifest['files'][key]).convert('RGBA')
            base.alpha_composite(layer)
    base.convert('RGB').save(out/'skin.png')
    return dict(source=hashlib.sha256((src/'Face.png').read_bytes()).hexdigest(),static_layers=[k for k in keep if k in manifest['order']])
if __name__=='__main__': print(build(Path(sys.argv[1]),Path(sys.argv[2])))
