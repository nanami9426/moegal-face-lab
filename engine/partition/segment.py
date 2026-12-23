"""OpenCV masks from predicted anime landmarks, face albedo and local surface curvature."""
import cv2, numpy as np
from scipy.optimize import least_squares
from pathlib import Path
from project import save,dump,read
NAMES=['other','skin','eye_R','eye_L','brow_R','brow_L','mouth','lash_R','lash_L']
RGB=np.array([[40,48,61],[237,205,163],[46,190,174],[37,144,204],[239,129,36],[216,156,28],[222,57,104],[65,64,163],[92,70,174]],'u1')
def colorize(label):return RGB[label][:,:,::-1].copy()
def disk(n):
    k=2*max(1,round(n))+1
    return cv2.getStructuringElement(cv2.MORPH_ELLIPSE,(k,k))
def close(a,n):return cv2.morphologyEx(a.astype('u1'),cv2.MORPH_CLOSE,disk(n))>0
def largest(a,minimum=0):
    n,m,st,c=cv2.connectedComponentsWithStats(a.astype('u1'))
    if n<2:return np.zeros_like(a,bool)
    lut=st[:,4]>minimum if minimum else np.arange(n)==(1+st[1:,4].argmax())
    lut[0]=False
    return lut[m]
def fill(a):
    cc=cv2.findContours(a.astype('u1'),cv2.RETR_EXTERNAL,cv2.CHAIN_APPROX_SIMPLE)[0]
    return cv2.drawContours(np.zeros(a.shape,'u1'),cc,-1,1,-1)>0
def aperture(pts,im,buf,D,scale):
    lo,hi=pts.min(0),pts.max(0)
    x0,y0=np.maximum(0,np.floor(lo-.18*D).astype(int));x1,y1=np.ceil(hi+.18*D).astype(int)
    sl=np.s_[y0:y1,x0:x1]
    center=pts.mean(0)
    w,h=hi-lo
    Y,X=np.indices(im[sl].shape[:2],dtype='f4')
    u=(X+x0-center[0])/w;v=(Y+y0-center[1])/h
    b,g,r=cv2.split(im[sl].astype('f4'))
    z=buf[sl][:,:,2]/(scale*D)
    ok=buf[sl][:,:,3]>=0
    hull=np.zeros(u.shape,'u1')
    cv2.fillConvexPoly(hull,cv2.convexHull(np.round(pts-[x0,y0]).astype('i4')),1)
    region=(cv2.dilate(hull,disk(.14*h))>0)&ok
    # Robust tangent patch from the interior, independent of absolute head size or depth.
    design=np.stack([np.ones_like(u),u,v,u*u,u*v,v*v],-1)
    core=(np.square(u/.32)+np.square(v/.30)<1)&ok
    if core.sum()<40:raise ValueError('Eye patch is too small')
    fit=design[core].astype('f8');target=z[core].astype('f8')
    beta=np.linalg.lstsq(fit,target,rcond=None)[0]
    for _ in range(5):
        weights=1./np.sqrt(1.+np.square((fit@beta-target)/.006))
        beta=np.linalg.lstsq(fit*weights[:,None],target*weights,rcond=None)[0]
    diff=z-design@beta
    sclera=(b>185)&(g>175)&(b>=r-4)&(g>=r-7)
    eye=region&(((diff<.027)&(diff>-.06))|(sclera&(diff<.13)))
    eye=fill(largest(close(eye,.009*w)))
    eye=cv2.morphologyEx(eye.astype('u1'),cv2.MORPH_OPEN,disk(.026*w))>0
    eye=fill(largest(eye))
    # Lash/crease evaluated independently from the globe material.
    ink=(g<156)&(r<210)&ok&~eye
    near=(cv2.dilate(eye.astype('u1'),disk(h*.32))>0)
    near &= (X+x0>=lo[0]-.12*w)&(X+x0<=hi[0]+.12*w)
    lashes=largest(close(ink&near,.009*w),.008*w*h)&~eye
    return sl,eye,lashes,dict(surface_fit=beta,raw_count=int(hull.sum()),refined_count=int(eye.sum())),hull
def stroke(pts,im,buf,D,scale,brow):
    x0,y0=np.maximum(0,(pts.min(0)-D*.14).astype(int))
    x1,y1=(pts.max(0)+D*.14).astype(int)
    sl=np.s_[y0:y1,x0:x1]
    a=im[sl];z=buf[sl][:,:,2]/(scale*D)
    p=pts-[x0,y0]
    w=np.ptp(p[:,0])
    t=(p[:,0]-p[:,0].min())/w
    Y,X=np.indices(z.shape);u=(X-p[:,0].min())/w
    b,g,r=cv2.split(a.astype('f4'))
    approx=np.polyfit(t,p[:,1],2)
    # Use local dark-line response above or below contrast gradient.
    response=cv2.morphologyEx(g,cv2.MORPH_BLACKHAT,disk(w*(.065 if brow else .06)))
    band=(u>=-.06)&(u<=1.06)&(np.abs(Y-np.polyval(approx,u))<w*(.105 if brow else .09))&(z>0.)
    if brow:
        # Vertical foreground strands are excluded by their depth step or large width.
        contrast=response.copy()
    else:
        contrast=np.maximum(response,(r-g)-np.median((r-g)[band]))
    if brow:
        # Skin under a brow is light. Most hair strands span the whole band.
        radius=max(1,round(.055*w))
        low=cv2.blur((g>167).astype('f4'),(max(1,radius//2),radius))
        support=(np.roll(low,-round(.085*w),axis=0)>.55)|(np.roll(low,-round(.105*w),axis=0)>.7)
        vertical=cv2.morphologyEx((g<153).astype('u1'),cv2.MORPH_OPEN,np.ones((round(.19*w),1),'u1'))
        band&=support&(vertical==0)
    valid=band&(contrast>27)
    if not valid.any():raise ValueError('No visible line near predicted feature')
    q=np.where(valid,contrast,0)
    yy=q.argmax(axis=0);xx=np.flatnonzero(q.max(0)>35)
    if len(xx)<.2*w:raise ValueError('Insufficient line support')
    coeff=least_squares(lambda c:(np.polyval(c,u[0,xx])-yy[xx]),approx,loss='soft_l1',f_scale=w*.015).x
    dist=abs(Y-np.polyval(coeff,u))
    width=.041 if brow else .028
    stroke=valid&(dist<width*w)&(contrast>np.maximum(34,.4*q.max(0)[None,:]))
    stroke=largest(close(stroke,w*.006),w*w*.00055)
    return sl,stroke,dict(poly=coeff,support=float(np.any(stroke,axis=0).sum()/w))
def segment(f,im,buf,d,occ,out):
    p=np.asarray(d['pixels']);D=d['eye_distance']
    h,w=im.shape[:2]
    labs=np.zeros((h,w),'u1')
    basic=labs.copy()
    # Skin is the connected light facial area around the nose, bounded by the landmarks.
    hull=np.zeros((h,w),'u1')
    perimeter=np.vstack([p[:5],p[10:4:-1]-[0,.13*D]])
    cv2.fillConvexPoly(hull,cv2.convexHull(np.int32(perimeter)),1)
    inside=largest(close((hull==1)&(im[:,:,2]>177)&(im[:,:,1]>108)&(buf[:,:,3]>=0),D*.014))
    labs[fill(inside)]=1
    # Exclude long dark strands from the skin at the temples.
    dark=cv2.morphologyEx((im[:,:,1]<146).astype('u1'),cv2.MORPH_OPEN,np.ones((round(.20*D),1),'u1'))
    labs[dark>0]=0
    metrics={}
    for i in range(2):
        pts=p[11+i*6:17+i*6]
        sl,eye,lash,info,coarse=aperture(pts,im,buf,D,f['span']/f['size'])
        labs[sl][eye]=2+i;labs[sl][lash]=7+i
        basic[sl][coarse>0]=2+i
        metrics[NAMES[2+i]]=info
    for i,pts in enumerate((p[5:8],p[8:11],p[[24,25,26,27]])):
        sl,mask,info=stroke(pts,im,buf,D,f['span']/f['size'],i<2)
        labs[sl][mask]=4+i
        if i==2:pts=np.array([p[24],(p[25]+p[27])/2,p[26]])
        cv2.polylines(basic,[np.int32(pts)],False,4+i,max(1,round(D*(.022 if i<2 else .009))))
        metrics[NAMES[4+i]]=info
    labs[buf[:,:,3]<0]=0
    labels=labs.copy();labels[occ]=0
    basic[occ]=0
    save(out/'coarse.png',basic);save(out/'labels.png',labs)
    save(out/'regions.png',colorize(labs));save(out/'visible.png',labels)
    for j,k in enumerate(NAMES[2:],2):
        if k not in metrics:metrics[k]={}
        mask=labs==j
        metrics[k].update(pixels=int(mask.sum()),hidden_by_fringe=int((mask&occ).sum()))
        if mask.any():
            y,x=np.where(mask)
            metrics[k].update(center=[x.mean(),y.mean()],box=[x.min(),y.min(),x.max(),y.max()])
    dump(out/'segmentation.json',metrics)
    return labs,metrics
if __name__=='__main__':
    import sys
    o=Path(sys.argv[1])
    im=cv2.imread(str(o/'exposed.png'))
    segment(read(o/'frame.json'),im,np.load(o/'nobangs.npy'),read(o/'features.json'),cv2.imread(str(o/'occlusion.png'),0)>0,o)
