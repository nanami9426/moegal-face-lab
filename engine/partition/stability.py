"""Sensitivity check on the same raw mesh. Change only the detector input framing."""
from pathlib import Path
from project import Scene,save,read,dump,xy,world
from probe import zoom
from isolate import isolate
from segment import segment,NAMES
from detector.detect import detect
import cv2,numpy as np,sys
src,base,dest=map(Path,sys.argv[1:4])
dest.mkdir(exist_ok=False,parents=True)
s=Scene(src);old=s.upper.copy()
f0=read(base/'frame.json')
vis0=cv2.imread(str(base/'visible.png'),0)
res={}
for size,dx,dy,factor in [(1024,0,0,1),(2048,0,0,1),(1536,.035,-.02,1.08)]:
    run=dest/str(size);run.mkdir()
    s.upper=dict(size=size,center=np.array(old['center'])+np.array([dx,dy])*old['span'],span=old['span']*factor)
    s.initial(run)
    obs=detect(run/'front.png')
    f,im,front,d=zoom(s,obs,run)
    im,buf,occ,_=isolate(s,f,d,front,run)
    labels,stats=segment(f,im,buf,d,occ,run)
    labels[occ]=0
    basis=np.float32([[0,0],[0,1000],[1000,0]])
    M=cv2.getAffineTransform(basis,xy(world(basis,f),f0).astype('f4'))
    vis=cv2.warpAffine(labels,M,vis0.shape[::-1],flags=cv2.INTER_NEAREST)
    data={}
    for i in range(2,7):
        p=(vis==i);q=(vis0==i)
        shift=float(np.linalg.norm(np.argwhere(p).mean(0)-np.argwhere(q).mean(0))*1000*f0['span']/f0['size'])
        data[NAMES[i]]=dict(center_shift_mm=shift,iou=float((p&q).sum()/(p|q).sum()))
    res[str(size)]=dict(detector=s.upper,score=obs['score'],comparison=data)
    dump(dest/'stability.json',res)
    print(size,[(k,round(m['iou'],3),round(m['center_shift_mm'],3)) for k,m in data.items()])
