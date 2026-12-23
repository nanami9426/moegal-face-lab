"""Locate baked-in under-jaw ink on the original UV0. Work in surface space across UV cuts."""
import numpy as np
from scipy.spatial import cKDTree
import cv2
import json
from pathlib import Path

def raster(uvw,xyz,tri,w,h):
    # UV0 texel centres, interpolated 3D positions, one sample per atlas address.
    t=uvw[tri]*np.array([w,h])-.5
    ij=np.ceil(t.min(1)).astype('i4')
    wh=np.maximum(0,np.floor(t.max(1)).astype('i4')+1-ij)
    ct=wh.prod(1)
    if ct.sum()>8e6:raise ValueError("Unusually stretched or unwrapped UVs in the jaw region")
    n=np.repeat(np.arange(len(ct)),ct)
    ix=np.arange(len(n))-(np.cumsum(ct)-ct)[n]
    xy=ij[n]+np.stack([ix%wh[n,0],ix//wh[n,0]],1)
    a,b,c=t.transpose(1,0,2)
    cross=lambda a,b:a[:,0]*b[:,1]-a[:,1]*b[:,0]
    det=cross(b-a,c-a)
    ok=(abs(det[n])>1e-8)&(xy[:,0]>=0)&(xy[:,1]>=0)&(xy[:,0]<w)&(xy[:,1]<h)
    n,xy=n[ok],xy[ok]
    v=cross(xy-a[n],(c-a)[n])/det[n]
    z=cross((b-a)[n],xy-a[n])/det[n]
    u=1-v-z
    ok=(np.minimum(u,np.minimum(v,z))>=-1e-6)
    bc=np.stack([u,v,z],1)[ok]
    p=(bc[:,:,None]*xyz[tri[n[ok]]]).sum(1)
    q=xy[ok]
    _,j=np.unique(q[:,1]*w+q[:,0],return_index=True)
    return q[j],p[j]

def localframe(run):
    f=json.loads((run/'frame.json').read_text())
    d=json.loads((run/'features.json').read_text())
    s=f['span']/f['size']
    chin=(np.array(d['pixels'][2])-(f['size']-1)*.5)*[s,-s]+np.array(f['center'])
    return np.r_[chin,f['pivotZ']],s*d['eye_distance']

def zone(q,extra=0.):
    x,y,z=q.T
    a=np.abs(x)
    return (a<.82+extra)&(y<.32+.74*a+extra)&(y>-.40-extra)&(z<-.075+extra)&(z>-1.39-extra)

def correction(im,uv,pos,tri,run,debug=None):
    h,w=im.shape[:2]
    center,D=localframe(run)
    q=((pos-center)/D).astype('f4')
    idx=np.flatnonzero(zone(q,.09)[tri].all(1))
    xy,p=raster(uv,q,tri[idx],w,h)
    if len(p)<500:raise ValueError('Insufficient surface samples for neck inspection')
    pixel=im[xy[:,1],xy[:,0]].astype('f4')
    b,g,r=pixel.T
    inside=zone(p)&(p[:,2]<-.25)&(p[:,1]<.26+.64*np.abs(p[:,0]))&((p[:,2]>-1.12)|(p[:,1]>.22))
    # Estimate well-lit local skin tone from the central lower face.
    source=cv2.imread(str(run/'exposed.png'))
    labels=cv2.imread(str(run/'labels.png'),0)
    tone=np.median(source[labels==1],axis=0)
    tg,tr=tone[1:]
    # Reject line pigment, preserve broad natural pink shadow.
    skin=(r>tr*.88)&(g>tg*.712)&(g<r-2)&(b<g+15)&(g>r*.64)
    if skin.sum()<250:raise ValueError('Too few skin anchors for the neck')
    near=cKDTree(p)
    # Use the underlying 3D neighbourhood, even between disjoint texture islands.
    d,j=near.query(p,k=80,workers=4)
    support=skin[j].mean(1)
    refs=cKDTree(p[skin])
    dist,id0=refs.query(p,k=28,workers=4)
    weights=np.exp(-np.square(dist/.046))
    avg=(pixel[skin][id0]*weights[:,:,None]).sum(1)/np.maximum(weights.sum(1)[:,None],1e-10)
    delta=avg[:,1]-g
    chroma=(r-g)-(avg[:,2]-avg[:,1])
    # Low-support pixels on hair and background surfaces are excluded.
    candidates=inside&(dist[:,0]<.052)&((support>.235)|((r-g>52)&(support>.045)&(dist[:,0]<.036)))
    flagged=candidates&((delta>23)|((chroma>15)&(delta>12)))
    if debug:
        np.savez(debug/'neck.npz',p=p,xy=xy,flagged=flagged,support=support,delta=delta,pixel=pixel,inside=inside,avg=avg,dist=dist[:,0])
    corrected=im.copy()
    if not flagged.any():return corrected,dict(status="no_candidate",sample_count=len(xy))
    # Close to a detected stroke, also correct the lighter red fringe and antialiasing.
    d0=cKDTree(p[flagged]).query(p,k=1)[0]
    blend=(np.clip((.041-d0)/.026,0.,1.)*np.clip((delta-2)/12,0.,1.)*candidates)
    # Soften remaining narrow light rims without flattening the large shadow.
    # Use an independent, wider 3D kernel on the original clean samples.
    adjacent=(d0<.112)&candidates&((r>tr*.84)|flagged)
    u=np.flatnonzero(adjacent)
    ds,js=refs.query(p[u],k=110,workers=4)
    kernel=np.exp(-np.square(ds/.052))
    low=(pixel[skin][js]*kernel[:,:,None]).sum(1)/kernel.sum(1)[:,None]
    smooth=np.clip((.112-d0[u])/.074,0.,1.)*.89
    target=pixel[u]+(avg[u]-pixel[u])*blend[u,None]
    avg[u]=target+(low-target)*smooth[:,None]
    blend[u]=1.
    fix=blend>.01
    repl=pixel+(avg-pixel)*blend[:,None]
    x,y=xy[fix].T
    corrected[y,x]=np.clip(np.rint(repl[fix]),0,255).astype('u1')
    # Fill only narrow UV gutters near the changed islands to prevent minification bleed.
    rad=3
    offsets=np.indices((rad*2+1,)*2).reshape(2,-1).T-rad
    expanded=np.unique((xy[fix,None,:]+offsets).reshape(-1,2),axis=0)
    e=expanded[(expanded>=0).all(1)&(expanded<[w,h]).all(1)]
    ed,ei=cKDTree(xy).query(e,k=1)
    ex,ey=e.T
    old=im[ey,ex].astype('f4')
    fd,fi=cKDTree(xy[fix]).query(e,k=1)
    ei=np.flatnonzero(fix)[fi]
    pad=(ed>0)&(fd<=rad+.1)&(old[:,1]<avg[ei,1]-6)&((fd<1.5)|(np.linalg.norm(old-pixel[ei],axis=1)<128))
    corrected[ey[pad],ex[pad]]=np.uint8(np.clip(np.rint(avg[ei[pad]]),0,255))
    after=corrected[y,x].astype('f4')
    before=pixel[flagged];fresh=corrected[xy[flagged,1],xy[flagged,0]].astype('f4')
    report=dict(status="review",sample_count=len(xy),surface_triangles=len(idx),skin_anchors=int(skin.sum()),flagged=int(flagged.sum()),
        adjusted=int(np.any(after!=pixel[fix],axis=1).sum()),padding=int(pad.sum()),centre=center.tolist(),D=D,
        rgb_before=np.median(before[:,::-1],axis=0).tolist(),rgb_after=np.median(fresh[:,::-1],axis=0).tolist())
    return corrected,report

def bake(source,run,out,debug=None,extra=None):
    import pygltflib as gl
    if __package__:from .attach import array,image_bytes
    else:from attach import array,image_bytes
    g=gl.GLTF2.load_binary(str(source));blob=g.binary_blob()
    prim=g.meshes[0].primitives[0]
    pos=array(g,blob,prim.attributes.POSITION,'VEC3',5126)
    uv=array(g,blob,prim.attributes.TEXCOORD_0,'VEC2',5126)
    tri=array(g,blob,prim.indices,'SCALAR',g.accessors[prim.indices].componentType).reshape(-1,3)
    ix=g.textures[g.materials[prim.material].pbrMetallicRoughness.baseColorTexture.index].source
    im=cv2.imdecode(np.frombuffer(image_bytes(g,blob,ix),'u1'),cv2.IMREAD_COLOR)
    corrected,report=correction(im,uv,pos,tri,run,debug=debug)
    from .fringe import protect
    corrected,fringe=protect(corrected,pos,uv,tri,run,debug,extra)
    report['fringe']=fringe
    out.mkdir(parents=True,exist_ok=True)
    assert cv2.imwrite(str(out/'Base.png'),corrected,[cv2.IMWRITE_PNG_COMPRESSION,3])
    assert cv2.imwrite(str(out/'ChangeMask.png'),np.uint8(np.any(corrected!=im,axis=2))*255)
    (out/'seam.json').write_text(json.dumps(report,indent=2),encoding='utf8')
    return report
