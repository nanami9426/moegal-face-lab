"""Produce the UE eye anchor and orbit centre from the detected face, in model-local cm."""
import json
from pathlib import Path
import numpy as np
def setup(partition,ready,maps):
    read=lambda f:json.loads(f.read_text(encoding='utf8'))
    frame=read(partition/'frame.json')
    iris=read(partition/'iris.json')
    d=read(partition/'features.json')
    n=frame['size']
    xy=np.mean([i['center'] for i in iris.values()],axis=0)
    unit=frame['span']/n
    mid=np.array(frame['center'])+(xy-(n-1)*.5)*[unit,-unit]
    z=float(np.median(d['depth'][11:23]))
    eye=100*np.array([z,-mid[0],mid[1]])
    focus=100*np.array([frame['pivotZ'],-frame['center'][0],frame['center'][1]])
    bounds=read(ready/'preflight.json')['bounds']
    h=100*(bounds[1][1]-bounds[0][1])
    # Allow headroom above the eye-based focus even for taller hairstyles.
    scale=max(100*unit*d['eye_distance']*4.2,2.32*(100*bounds[1][1]-focus[2]))/32
    if not np.isfinite([*eye,*focus,h,scale]).all() or h<=0 or not (h*.55<eye[2]<h*1.01) or scale<=0:
        raise ValueError("Invalid head framing")
    fmt=lambda v:'(X=%.6f,Y=%.6f,Z=%.6f)'%tuple(v)
    (maps/'portrait.ini').write_text('[FaceLab]\nEyePosition='+fmt(eye)+'\nFocus='+fmt(focus)+f'\nHeightCm={h:.6f}\nFaceScale={scale:.6f}\n',encoding='ascii')
if __name__=='__main__':
    import sys
    setup(*map(Path,sys.argv[1:]))
