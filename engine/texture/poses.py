"""Render a small proof strip directly from the measured data (no GLB edit)."""
from pathlib import Path
import sys
import numpy as np
import eye_layers as e

def proof(folder):
    d=e.read(folder/'parameters.json')
    u,v=d['eyes']
    eyes=d['eyes']
    w=max(i['span'] for i in eyes)
    pad=.30*w
    x=u['origin']-pad
    y=min(np.min(np.asarray(i['outline'])[:,1])-(i['fold'] or 1.4*i['thickness']) for i in eyes)-.105*w
    width=v['origin']-u['origin']+2*pad
    height=max(np.max(np.asarray(i['outline'])[:,1]) for i in eyes)+.10*w-y
    out_w=1060
    out_h=round(out_w*height/width)
    rows=[]
    import cv2
    for g,b in [((0,0),0),((.34,-.05),0),((-.12,.05),.53),((0,0),(1.,0.)),((0,0),1.)]:
        defs,ink,_,_=e.build_layers(d,g,b)
        svg=(f'<svg xmlns="http://www.w3.org/2000/svg" width="{out_w}" height="{out_h}" viewBox="{x} {y} {width} {height}">'
             +f'<rect width="200%" height="200%" x="{x-width*.4}" y="{y-height*.4}" fill="{e.color(d["skin"]["tone"])}"/>'
             +defs+ink+'</svg>')
        row=cv2.imdecode(np.frombuffer(e.raster(svg),'u1'),cv2.IMREAD_COLOR)
        rows.append(row)
    (folder/'poses.png').write_bytes(cv2.imencode('.png',np.concatenate(rows))[1].tobytes())
if __name__=='__main__':
    proof(Path(sys.argv[1]))
