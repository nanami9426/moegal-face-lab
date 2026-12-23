"""Render discrete eyelid poses on the actual neutral Blender scene."""
from pathlib import Path
import sys,json,subprocess
from eye_layers import draw,raster
from sample import read,write

def render(base,dst,blender):
    dst.mkdir(exist_ok=False,parents=True)
    measurements=read(base/'parameters.json')
    prefix=(base/'Face.svg').read_text(encoding='utf8').split('<defs>')[0]
    assert '<image ' in prefix and prefix.endswith('/>')
    variants={
        'half':dict(blink=[.52,.52]),'wink':dict(blink=[1.,0.]),
        'closed':dict(blink=[1.,1.]),'gaze':dict(gaze=[.35,-.08])
    }
    write(dst/'poses.json',variants)
    for name,args in variants.items():
        (dst/(name+'.png')).write_bytes(raster(prefix+draw(measurements,**args)+'</svg>'))
    cmd=[blender,'-b','--factory-startup','--disable-autoexec','-noaudio','--python-exit-code','1','-t','8',
         str(base/'views/MToon.blend'),'-P',str(Path(__file__).resolve().parent/'render/states.py'),'--',str(dst.resolve())]
    subprocess.run(cmd,check=True)
if __name__=='__main__':render(Path(sys.argv[1]),Path(sys.argv[2]),sys.argv[3])
