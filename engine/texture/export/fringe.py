"""UV0 colour repair restricted to disconnected strands in the frontal crop."""
import json
from pathlib import Path
import numpy as np
import cv2
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components
from scipy.spatial import cKDTree
from .seam import raster

def strands(run,pos,tri):
    f=json.loads((run/'frame.json').read_text())
    d=json.loads((run/'features.json').read_text())
    p=np.asarray(d['pixels']);D=d['eye_distance']
    n=f['size'];px=f['span']/n
    mid=p[23]
    z0=d['depth'][23]
    uv=(pos[:,:2]-f['center'])*[1/px,-1/px]+(n-1)/2
    norm=(uv-mid)/D
    # Recompute connected components. Front bangs sit on separate sheets below the crown.
    roi=(np.abs(norm[:,0])<1.)&(uv[:,1]>p[5:11,1].min()-.22*D)&(uv[:,1]<p[2,1]+.06*D)&(pos[:,2]>z0-.82*px*D)&(pos[:,2]<z0+.6*px*D)
    ids=np.flatnonzero(roi[tri].all(1))
    used,sel=np.unique(tri[ids].ravel(),return_inverse=True)
    xyz=pos[used]
    _,weld=np.unique(xyz.view(np.dtype((np.void,12))).reshape(-1),return_inverse=True)
    it=weld[sel].reshape(-1,3)
    graph=coo_matrix((np.ones(it.size,'u1'),(it.ravel(),np.roll(it,1,1).ravel())),shape=(weld.max()+1,)*2)
    ncl,lab=connected_components(graph,directed=False)
    color=lab[it[:,0]]
    seed=np.argmin((norm[used]**2).sum(1)+((xyz[:,2]-z0)/(px*D))**2)
    other=color!=lab[weld[seed]]
    ok=(np.bincount(color)[color]>45)&other
    centers=uv[tri[ids]].mean(1)
    screen=np.clip(centers.round().astype('i4'),0,n-1)
    occ=cv2.imread(str(run/'occlusion.png'),0)
    if occ is None:raise ValueError('Partition occlusion.png missing')
    occ_hit=occ[screen[:,1],screen[:,0]]>0
    picked=[]
    for i in np.unique(color[ok]):
        take=(color==i)
        if occ_hit[take].mean()>.25 and np.quantile(centers[take,1],.98)<p[11:23,1].mean():
            picked.extend(ids[take])
    t=np.array(picked,dtype='i8')
    return t,np.c_[norm,(pos[:,2]-z0)/(px*D)],(p-mid)/D

def protect(im,pos,uv,tri,run,debug=None,extra=None):
    ids,q,p=strands(run,pos,tri)
    if len(ids)<25:return im,dict(strand_triangles=len(ids),status='no_detached_strand')
    if extra is not None:ids=np.union1d(ids,extra)
    h,w=im.shape[:2]
    xy,pt=raster(uv,q,tri[ids],w,h)
    x,y,z=pt.T
    pix=im[xy[:,1],xy[:,0]].astype('f4')
    b,g,r=pix.T
    # Approximate the original projected eyebrow stripe across each isolated strand.
    eyebrow=np.zeros_like(x)
    for group in [p[5:8],p[8:11]]:
        side=x*np.sign(group[:,0].mean())>=0
        eyebrow[side]=np.polyval(np.polyfit(group[:,0],group[:,1],2),x[side])
    brow=(np.abs(y-eyebrow)<.065)&(np.abs(x)>.14)
    target=(r-g>55)|(r>195)|(g>150)|brow
    normal=~target
    if normal.sum()<120:return im,dict(strand_triangles=len(ids),status='insufficient_hair_support')
    coords=pt*[1.75,1.,1.7]
    dist,j=cKDTree(coords[normal]).query(coords,k=22,workers=4)
    mid=np.median(pix[normal][j],axis=1)

    mix=np.maximum(np.clip((r-g-47)/16,0,1),np.clip((g-140)/32,0,1))
    weight=np.maximum(mix,brow*np.clip((np.linalg.norm(pix-mid,axis=1)-7)/16,0,1))
    weight*=np.clip((.19-dist[:,0])/.07,0,1)
    a=p[5:11,1].mean()
    # Prevent hard steps across the edges of the original painted brow.
    repaired=pix+(mid-pix)*weight[:,None]
    d0,links=cKDTree(coords).query(coords,k=42,workers=4)
    kernel=np.exp(-np.square(d0/.029))
    smooth=(repaired[links]*kernel[:,:,None]).sum(1)/kernel.sum(1)[:,None]
    strength=np.clip((y-a+.19)/.13,0.,1.)*.81
    repaired+=strength[:,None]*(smooth-repaired)
    mid=repaired
    weight=np.maximum(weight,np.clip((y-a+.19)/.08,0.,1.))
    weight=np.where(np.linalg.norm(mid-pix,axis=1)>2.,weight,0.)
    changed=weight>.02
    if not changed.any():return im,dict(strand_triangles=len(ids),status='no_outlier')
    out=im.copy()
    out[xy[:,1],xy[:,0]]=np.uint8(np.clip(np.rint(pix+(mid-pix)*weight[:,None]),0,255))
    # Only grow one pixel past UV edges when the gutter has the same anomalous hue.
    step=np.indices((3,3)).reshape(2,-1).T-1
    candidates=np.unique((xy[changed,None,:]+step).reshape(-1,2),axis=0)
    a=candidates[(candidates>=0).all(1)&(candidates<[w,h]).all(1)]
    ed,ei=cKDTree(xy).query(a,k=1)
    ax,ay=a.T
    old=im[ay,ax].astype('f4')
    pad=changed[ei]&(ed>0)&(ed<1.5)&((old[:,1]>150)|(old[:,2]-old[:,1]>52)|(brow[ei]&(np.linalg.norm(old-pix[ei],axis=1)<30)))
    out[ay[pad],ax[pad]]=out[xy[ei[pad],1],xy[ei[pad],0]]
    if debug:np.savez(debug/'strand.npz',pt=pt,xy=xy,changed=changed,raw=pix,mid=mid,y=eyebrow,ids=ids)
    return out,dict(strand_triangles=len(ids),sample_count=len(pt),corrected=int(changed.sum()),near_brow=int((brow&changed).sum()),padding=int(pad.sum()))

def continue_strand(run,fit,pos,tri,seed):
    # Follow a bright, skin-coloured region only where the same bang stands
    # well in front of the brow. Protect the iris and the actual lash line.
    from scipy.spatial import cKDTree
    d=json.loads((run/'features.json').read_text())
    D=fit['D'];n=fit['n'];scale=fit['scale']
    ids=np.unique(tri[seed])
    step=D/scale
    low=pos[ids].min(0)-step*.20;high=pos[ids].max(0)+step*.20
    mask=((pos>=low)&(pos<=high)).all(1)
    q=np.flatnonzero(mask[tri].all(1))
    xyz=pos[tri[q]].mean(1)
    dist=cKDTree(pos[ids]).query(xyz)[0]/step
    xl=(xyz[:,:2]-fit['origin'])*[scale,-scale]+(n-1)/2
    u,v=((xl-fit['center'])/D).T
    term=np.column_stack([np.ones_like(u),u,v,u*u,v*v,u*v,u*u*v,u**4])
    depth=(xyz[:,2]*scale-term@fit['coefficients'])/D
    p=np.array(d['pixels'])
    top=np.where(u<0,p[12,1],p[18,1])
    lab=cv2.imread(str(run/'labels.png'),0)
    x,y=np.clip(np.rint(xl).astype(int),0,n-1).T
    # Conservative extension is limited to the upper face, never eye-white or iris.
    band=(y<top-.012*D)&(y>p[5:11,1].min()-.21*D)
    # Reject false positives on the crest of the upper lashes. A bright tip
    # which crosses the coarse lash label must remain continuous across the
    # neighbouring faces. Close narrow gaps using a 3D distance test.
    broad=(dist<.165)&(depth>.059)&band&~np.isin(lab[y,x],[2,3,7,8])
    points=xyz[broad]
    if len(points):
        fill=(cKDTree(points).query(xyz)[0]<step*.026)&(depth>.073)&(y<top-.033*D)
        broad|=fill&~np.isin(lab[y,x],[2,3])
    return q[broad]
