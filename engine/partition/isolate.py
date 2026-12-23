"""Separate bangs from the underlying mesh by working on a local welded vertex graph."""
import numpy as np,cv2
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components
from project import xy,save,dump,read,Scene
from pathlib import Path
def isolate(s,f,d,front,out):
    p=np.asarray(d['pixels']);D=d['eye_distance']
    depth=front[:,:,2]; px=f['span']/f['size']
    mid=p[23]
    z0=depth[round(mid[1]),round(mid[0])]
    # Local graph only. The face and fringe often join on the crown.
    uv=xy(s.pos,f)
    norm=(uv-mid)/D
    roi=(np.abs(norm[:,0])<1.) & (uv[:,1]>p[5:11,1].min()-.22*D)&(uv[:,1]<p[2,1]+.06*D)&(s.pos[:,2]>z0-.82*px*D)&(s.pos[:,2]<z0+.6*px*D)
    tri_index=np.flatnonzero(roi[s.tri].all(1))
    t=s.tri[tri_index];used,sel=np.unique(t.ravel(),return_inverse=True)
    xyz=s.pos[used]
    _,weld=np.unique(xyz.view(np.dtype((np.void, 12))).reshape(-1),return_inverse=True)
    it=weld[sel].reshape(-1,3)
    n=weld.max()+1
    graph=coo_matrix((np.ones(it.size,'u1'),(it.ravel(),np.roll(it,1,1).ravel())),shape=(n,n))
    ncl,lab=connected_components(graph,directed=False)
    color=lab[it[:,0]]
    seed=np.argmin(((norm[used]**2).sum(axis=1)+((xyz[:,2]-z0)/(px*D))**2))
    chosen=lab[weld[seed]]
    keep=color==chosen
    idx=tri_index[keep]
    print('region',len(t),'components',ncl,'nose',keep.sum(),'sizes',sorted(np.bincount(color),reverse=True)[:9])
    original=s.ibo
    s.ibo=s.ctx.buffer(s.tri[idx].copy())
    im,buf=s.render(f)
    s.ibo.release();s.ibo=original
    ok=buf[:,:,3]>=0
    buf[:,:,3][ok]=idx[buf[:,:,3][ok].astype(int)]
    occ=ok & (depth-buf[:,:,2]>.004*px*D)
    report=dict(tested_triangles=len(t),components=int(ncl),kept_triangles=int(len(idx)),occluded_pixels=int(occ.sum()),nose_component=int(chosen))
    dump(out/'isolate.json',report)
    save(out/'exposed.png',im)
    save(out/'occlusion.png',occ.astype('u1')*255)
    return im,buf,occ,idx
if __name__=='__main__':
    import sys
    s=Scene(sys.argv[1]);out=Path(sys.argv[2])
    f=read(out/'frame.json');d=read(out/'features.json')
    im,buf,occ,idx=isolate(s,f,d,np.load(out/'debug.npy'),out)
    np.save(out/'nobangs.npy',buf)
    np.save(out/'idx.npy',idx)
