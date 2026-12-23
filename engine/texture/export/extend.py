"""Grow coverage along welded mesh edges. No physical edits, hair stays on UV0."""
import numpy as np,cv2,json
from pathlib import Path
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import dijkstra
def extend(run,patch,tri,pos,center,n,span):
    lab=cv2.imread(str(run/'labels.png'),0)
    im=cv2.imread(str(run/'exposed.png'))
    d=json.loads((run/'features.json').read_text(encoding='utf8'))
    D=d['eye_distance'];px=D*span/n
    p=np.array(d['pixels'])
    # Limit to bands around the measured eyes and brows.
    m=np.uint8((lab>=2))
    band=cv2.distanceTransform(1-m,cv2.DIST_L2,5)<.10*D
    hair=cv2.morphologyEx(np.uint8(im[:,:,1]<156),cv2.MORPH_OPEN,np.ones((round(.21*D),1),np.uint8))
    eyezone=(cv2.distanceTransform(np.uint8(~np.isin(lab,[2,3])),cv2.DIST_L2,5)<.037*D)
    eligible=band & ((hair==0)|eyezone)
    mouth=cv2.distanceTransform(np.uint8(lab!=6),cv2.DIST_L2,5)<.065*D
    eligible |= mouth
    # Only the steep walls of the eyes need rear coverage. Avoid extraneous
    # triangles along the back of a thin fringe or temple.
    locus=eyezone|(lab!=0)|(cv2.distanceTransform(np.uint8(lab==0),cv2.DIST_L2,5)<.023*D)
    eligible &= locus|mouth
    vertical=cv2.blur(np.float32(im[:,:,1]<160),(3,max(7,round(.177*D))))
    eligible |= (cv2.distanceTransform(np.uint8(~np.isin(lab,[4,5,7,8])),cv2.DIST_L2,5)<.060*D)&(vertical<.59)
    coord=(pos[:,:2]-center)*[n/span,-n/span]+(n-1)/2
    x,y=coord.round().astype('i4').T
    extended=eligible[y.clip(0,n-1),x.clip(0,n-1)]
    k=np.where(extended[tri].any(1))[0]
    vs,inv=np.unique(tri[k].ravel(),return_inverse=True)
    coords,ids=np.unique(pos[vs],axis=0,return_inverse=True)
    loc=ids[inv].reshape(-1,3)
    edges=np.unique(np.sort(np.c_[loc.ravel(),np.roll(loc,1,axis=1).ravel()],axis=1),axis=0)
    weights=np.linalg.norm(coords[edges[:,0]]-coords[edges[:,1]],axis=1)
    A=coo_matrix((weights,(edges[:,0],edges[:,1])),shape=(len(coords),)*2).tocsr()
    known=np.unique(loc[patch[k]])
    dist=dijkstra(A,directed=False,indices=known,min_only=True,limit=.29*px)
    keep=(np.mean(dist[loc],axis=1)<.25*px)&(extended[tri[k]].sum(axis=1)>=2)
    out=patch.copy();out[k[keep]]=True
    return out

def unwrap(run,world,pix,n,span,seen):
    # Use the actual curvature model from the partition stage instead of assuming a spherical eyeball.
    s=json.loads((run/'segmentation.json').read_text(encoding='utf8'))
    d=json.loads((run/'features.json').read_text(encoding='utf8'))
    D=d['eye_distance'];p=np.array(d['pixels'])
    result=pix.copy()
    def fade(v):
        v=np.clip(v,0.,1.)
        return v*v*(3.-2.*v)
    from scipy.ndimage import maximum_filter,gaussian_filter
    xy=np.clip(np.rint(pix).astype(int),0,n-1)
    z=np.zeros((n,n),'f4')
    np.maximum.at(z,(xy[:,1],xy[:,0]),world[:,2]*n/span)
    z=gaussian_filter(maximum_filter(z,size=max(3,round(.022*D))),2.0)
    hidden=z[xy[:,1],xy[:,0]]-world[:,2]*n/span
    for i,side in enumerate(('R','L')):
        shape=s['eye_'+side]
        pts=p[11+i*6:17+i*6]
        w,h=np.ptp(pts,axis=0);cx,cy=pts.mean(0)
        u=(pix[:,0]-cx)/w;v=(pix[:,1]-cy)/h
        surf=np.stack([np.ones_like(u),u,v,u*u,u*v,v*v],1)@np.array(shape['surface_fit'])
        relief=(world[:,2]*n/(span*D)-surf)*D
        sign=1-2*i
        inside=u*sign
        mask=fade((inside-.15)/.22)*fade((.70-inside)/.19)*fade((v+.32)/.22)*fade((.54-v)/.18)
        # Steep recess of the fused lash folds over the iris at oblique angles.
        # Shift only the inner wall in UV. Leave the fitted cornea fixed.
        occult=fade((hidden-.013*w)/(.072*w))*(~seen)
        wall=mask*np.maximum(occult,fade((relief-.01*w)/(.108*w)))
        result[:,1]-=wall*np.clip((cy+.02*h)-pix[:,1],0,.055*h)
        delta=mask*np.clip((relief-.012*w)*.68,0,.135*w)
        result[:,0]+=sign*(delta*.83+mask*occult*w*.014)
    from scipy.spatial import cKDTree
    dist,neighbours=cKDTree(world).query(world,k=14)
    weights=np.exp(-np.square(dist*n/span/(D*.019)))
    weights/=weights.sum(axis=1,keepdims=True)
    change=result-pix
    for _ in range(4):
        change=(change[neighbours]*weights[:,:,None]).sum(1)
    import os
    if os.environ.get('FACE_DRAWING'):
        # The front drawing must stay continuous on visible inner lid vertices.
        # Preserve part of the old offset only as the surface turns away.
        # UV0 splits can have different visibility labels at an identical vertex.
        # Resolve once per physical point before assigning UV1. Keep all copies equal.
        _,inv=np.unique(np.ascontiguousarray(world).view(np.dtype((np.void,12))).ravel(),return_inverse=True)
        inv=inv.ravel()
        share=np.bincount(inv,weights=seen.astype(float))>0
        mean=np.stack([np.bincount(inv,weights=change[:,i]) for i in range(2)],axis=1)/np.bincount(inv)[:,None]
        change=(mean*np.where(share,.085,.55)[:,None])[inv]
    return pix+change
