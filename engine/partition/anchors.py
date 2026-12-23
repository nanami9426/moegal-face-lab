"""Optional, after partition. Recover a precise mesh point on the isolated face.
No adjustment to detection, UV or label results. Key 0-4 is left unsnapped."""
from pathlib import Path
import sys,numpy as np,cv2,hashlib
from project import Scene,read,dump,xy
from isolate import isolate
def compute(source,run,dest):
    with source.open('rb') as inp:assert hashlib.file_digest(inp,'sha256').hexdigest()==read(run/'trace.json')['sha256']
    dest.mkdir(exist_ok=False,parents=True)
    f=read(run/'frame.json');d=read(run/'features.json')
    labels=cv2.imread(str(run/'labels.png'),0)
    s=Scene(source);_,front=s.render(f)
    _,layer,occ,_=isolate(s,f,d,front,dest)
    groups={**{i:4 for i in range(5,8)},**{i:5 for i in range(8,11)},**{i:2 for i in range(11,17)},**{i:3 for i in range(17,23)},23:1,24:6,25:6,26:6,27:6}
    result=[]
    for k,j in groups.items():
        p=np.array(d['pixels'][k])
        y,x=np.where(labels==j)
        best=np.argmin((x-p[0])**2+(y-p[1])**2);x,y=int(x[best]),int(y[best])
        tri=int(layer[y,x,3]);assert tri>=0
        idx=s.tri[tri]
        pix=xy(s.pos[idx],f)
        bary=np.linalg.solve(np.vstack([pix.T,[1,1,1]]),np.array([x,y,1]))
        assert np.min(bary)>-.02
        pt=bary@s.pos[idx]
        error=np.linalg.norm(p-[x,y])*1000*f['span']/f['size']
        result.append(dict(keypoint=k,part_id=j,predicted_pixel=p,nearest_region_pixel=[x,y],shift_mm=float(error),
           triangle_source=tri,vertex_indices=idx,barycentric=bary,gltf_xyz=pt,source_uv0=bary@s.uv[idx],
           hidden_by_fringe=bool(occ[y,x]),needs_review=bool(occ[y,x] or error>1.0)))
    dump(dest/'points3d.json',dict(note='Raw source triangle order, glTF X,Y,Z. Auxiliary candidates only. Eyes are snapped to the eye region, not to the lid ridge.',points=result))
if __name__=='__main__':compute(*map(Path,sys.argv[1:4]))
