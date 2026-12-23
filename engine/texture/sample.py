"""Measure colour, lid edges, line positions and glints. No calibrated coordinates."""
import numpy as np,cv2,hashlib,json
from pathlib import Path
from scipy.ndimage import gaussian_filter1d
from scipy.optimize import least_squares

def read(path):return json.loads(Path(path).read_text(encoding='utf8'))
def write(path,obj):
    Path(path).write_text(json.dumps(obj,indent=2,default=lambda v:v.tolist(),allow_nan=False,ensure_ascii=False),encoding='utf8')
def digest(path):
    with open(path,'rb') as src:return hashlib.file_digest(src,'sha256').hexdigest()
def pct(im,mask,q=50):
    c=im[mask]
    if not len(c):raise ValueError("Part has no reliable samples")
    return np.percentile(c,q,axis=0)
def robust(x,y,degree,tol):
    k=np.polyfit(x,y,degree)
    return least_squares(lambda a:np.polyval(a,x)-y,k,loss='soft_l1',f_scale=tol).x
def columns(mask):
    y,x=np.where(mask)
    cols,idx=np.unique(x,return_inverse=True)
    a=np.full(len(cols),mask.shape[0]);b=np.zeros_like(a)
    np.minimum.at(a,idx,y);np.maximum.at(b,idx,y)
    return cols,a,b
def trace(mask):
    cnt=max(cv2.findContours(mask.astype('u1'),cv2.RETR_EXTERNAL,cv2.CHAIN_APPROX_NONE)[0],key=cv2.contourArea)[:,0].astype(float)
    smooth=gaussian_filter1d(cnt,sigma=max(1.,len(cnt)*.012),axis=0,mode='wrap')
    return smooth[::max(1,round(len(cnt)/120))]
def fit_stroke(im,mask,brow):
    x,top,bottom=columns(mask)
    mid=(x.min()+x.max())*.5;w=np.ptp(x)
    center=.5*(top+bottom)
    height=bottom-top+1
    t=(x-mid)/w
    coeff=robust(t,center,2,w*.009)
    good=np.abs(np.polyval(coeff,t)-center)<w*.036
    w0=np.quantile(height[good],.58)
    pigment=pct(im,mask,23 if brow else 20)
    return dict(mid=mid,span=w,poly=coeff,width=w0,rgb=pigment,
        residual=np.median(abs(np.polyval(coeff,t)-center)),coverage=good.sum()/(w+1))
def measure_eye(im,lab,i,iris):
    m=lab==i+2
    x,a,b=columns(m)
    x0=x.min() if not i else x.max();sign=1-2*i
    w=np.ptp(x);h=b.max()-a.min()
    u=sign*(x-x0)/w
    core=(u>.012)&(u<.925)
    upper=robust(u[core],a[core],3,.009*w)
    lash=lab==(i+7)
    # Constrain the upper lash to the band immediately above the eye.
    y0=np.polyval(upper,u)
    lx=[];sz=[];crease=[];cx=[]
    G=im[:,:,1]
    for col,t,edge in zip(x,u,y0):
        if t<.04 or t>.91:continue
        inds=np.where(lash[:max(0,int(edge)+2),col])[0]
        if len(inds)<w*.03:continue
        lines=np.split(inds,np.flatnonzero(np.diff(inds)>2)+1)
        line=max(lines,key=len)
        if abs(line[-1]-edge)>.075*w:continue
        lx.append(t);sz.append(edge-line[0])
        r=np.arange(int(max(0,line[0]-.22*w)),int(line[0]-.055*w))
        if len(r)>0 and G[r,col].min()<155:
            j=r[np.argmin(G[r,col])]
            crease.append(edge-j);cx.append(t)
    if len(sz)<w*.15:raise ValueError("Lash support is too small")
    thickness=np.median(sz)
    fold=np.median(crease) if len(crease)>len(sz)*.15 else None
    sclera=pct(im,m&(im[:,:,1]>202)&(im[:,:,2].astype('f4')>im[:,:,0]-6),58)
    lashpig=pct(im,lash,24)
    ir_center=np.array(iris['center']);rad=iris['radius']
    y,x=np.where(m)
    U,V=(x-ir_center[0])/rad,(y-ir_center[1])/rad
    dist=np.hypot(U,V)
    c=im[y,x];L=c.mean(1)
    # The dark pupil stands out from its two lateral neighbours at the same height.
    mid=(abs(U)<.43)&(abs(V)<.46)
    baseline=np.median(c[((abs(U)>.38)&(abs(U)<.66)&(abs(V)<.2))],axis=0)
    dark=mid & (L<np.mean(baseline)*.68)
    support=np.zeros_like(G);support[y[dark],x[dark]]=1
    n,ids,stat,cc=cv2.connectedComponentsWithStats(support)
    candidates=[j for j in range(1,n) if stat[j,4]>.014*rad**2 and np.linalg.norm(cc[j]-ir_center)<.36*rad]
    if candidates:
        j=max(candidates,key=lambda j:stat[j,4])
        pupil=cc[j]
        pupilr=np.clip((stat[j,4]/np.pi)**.5,.19*rad,.325*rad)
        pupilcol=pct(im,ids==j,24)
    else:
        pupil=ir_center.copy();pupil[1]-=.11*rad
        pupilr=.24*rad;pupilcol=np.percentile(c[mid],10,axis=0)
    # Estimate highlights inside the pigmented part only. Sclera excluded by radial gate.
    glint=(c.min(1)>222)&(dist<.97)&(V<.12)
    support.fill(0);support[y[glint],x[glint]]=1
    n,ids,stat,cc=cv2.connectedComponentsWithStats(support)
    spots=[]
    for j in np.argsort(-stat[1:,4])+1:
        if stat[j,4]>.002*rad**2 and np.linalg.norm(cc[j]-ir_center)<.93*rad:
            spots.append(dict(pos=cc[j],r=np.sqrt(stat[j,4]/np.pi),rgb=pct(im,ids==j,80)))
    # Colour profile excludes the pupil, its halo, the limbal rim and the eye whites.
    bands=[]
    for v in [-.71,-.36,-.08,.18,.42,.67]:
        sel=(abs(V-v)<.13)&(dist<.815)&(np.hypot(x-pupil[0],y-pupil[1])>.30*rad)&(c.min(1)<224)
        if sel.sum()<30:sel=(abs(V-v)<.15)&(dist<.85)
        if not sel.any():raise ValueError('Insufficient iris samples')
        bands.append(np.median(c[sel],axis=0))
    rim=(dist>.80)&(dist<1.11)&(L<100)
    rimcol=np.percentile(c[rim],27,axis=0) if rim.sum()>20 else lashpig
    contour=trace(m)
    return dict(origin=x0,direction=sign,span=w,height=h,top=upper,thickness=thickness,fold=fold,
        fold_samples=len(crease),sclera=sclera,lash=lashpig,outline=contour,rad=rad,center=ir_center,
        bands=np.array(bands),pupil=pupil,pupil_radius=pupilr,pupil_rgb=pupilcol,
        glints=spots[:2],rim= rimcol)
def skin_and_marks(im,labels,features):
    p=np.array(features['pixels']);D=features['eye_distance']
    y,x=np.indices(labels.shape,dtype='f4')
    r,g,b=cv2.split(im.astype('f4'))
    valid=(labels==1)&(r>=np.percentile(r[labels==1],4)-12)&(g>np.percentile(g[labels==1],4)-18)
    nose=p[23]
    near=np.hypot(x-nose[0],y-nose[1])<D*.06
    mark=near&(g<np.median(g[near])-39)
    my,mx=np.nonzero(mark)
    ndata=None
    if len(mx)>.00005*D**2:
        ndata=dict(x=np.median(mx),y=np.median(my),h=np.ptp(my),w=max(1,np.quantile(mx,.8)-np.quantile(mx,.2)),rgb=pct(im,mark,27))
    valid[near&~(g>np.median(g[near])-10)]=False
    # A normalised convolution of reliable skin samples only. Blend the measured
    # low-frequency colour field with the source at the edge of the same patch.
    def field(k):
        inp=np.dstack([im*valid[:,:,None],valid]).astype('f4')
        small=cv2.resize(inp,None,fx=.25,fy=.25,interpolation=cv2.INTER_AREA)
        low=cv2.GaussianBlur(small,(0,0),k*D*.25)
        return cv2.resize(low,labels.shape[::-1],interpolation=cv2.INTER_LINEAR)
    local=field(.046);broad=field(.136)
    tone=pct(im,valid)
    broad=(broad[:,:,:3]+tone*.03)/(broad[:,:,3:]+.03)
    field=(local[:,:,:3]+.115*broad)/(local[:,:,3:]+.115)
    # Fill unobserved texels with
    # the normalized low-frequency skin field, gently fading to median.
    # Preserve the gentle blush on the UV1/UV0 boundary from valid skin only.
    # Never re-use raw source RGB outside this set, even under the fringe.
    edge=cv2.distanceTransform(np.uint8(labels>0),cv2.DIST_L2,5)
    decorated=cv2.distanceTransform(np.uint8(labels<2),cv2.DIST_L2,5)
    t=np.clip(1.-edge/(D*.082),0.,1.)*np.clip((decorated/D-.04)/.052,0.,1.)
    base=field+(im-field)*(valid*t*np.clip((y-p[23,1])/D,0.,1.))[:,:,None]
    # Cheek accents are only retained when a compact dark component survives.
    parts=[];cheeks=[];edge_candidates=[]
    detail=cv2.GaussianBlur(g,(0,0),D*.0023)-cv2.GaussianBlur(g,(0,0),D*.0105)
    gx=cv2.Sobel(detail,cv2.CV_32F,1,0);gy=cv2.Sobel(detail,cv2.CV_32F,0,1)
    for i in [2,3]:
        ey,ex=np.nonzero(labels==i);cx=np.mean(ex);cy=np.mean(ey)
        validcheek=(abs(x-cx)<D*.29)&(y>ey.max()+.035*D)&(y<ey.max()+D*.27)&(labels==1)
        core=validcheek&(abs(x-cx)<D*.20)&(y<ey.max()+D*.21)
        if core.sum()>100:
            vals,directions=np.linalg.eigh(np.cov(gx[core],gy[core]))
            unit=directions[:,0];unit*=np.sign(unit[1])
            redshift=np.clip((tone[1]-g[core]),0,38)
            if vals[1]>1.55*vals[0] and redshift.mean()>7:
                cheeks.append(dict(center=np.average(np.c_[x[core],y[core]],axis=0,weights=redshift),
                    slope=unit[0]/unit[1],width=np.ptp(ex),contrast=redshift.mean(),texture_strength=detail[core].std()))
        q=(field[:,:,1]-g)
        n,ids,st,cc=cv2.connectedComponentsWithStats(np.uint8(validcheek&(q>29)))
        for j in range(1,n):
            if not (.000015*D**2<st[j,4]<.00065*D**2):continue
            if max(st[j,2:4])/min(st[j,2:4])>2.4:continue
            if q[ids==j].max()<43:continue
            # A dark patch cut by the outer silhouette is often a strand.
            # Require a complete ring of skin around a proposed cheek mark.
            radius=float(np.sqrt(st[j,4]/np.pi))
            px,py=np.rint(cc[j]).astype(int)
            if edge[py,px] <= 2*radius or edge[ids==j].min() <= 1:
                edge_candidates.append(dict(center=cc[j],radius=radius,clearance=float(edge[py,px])))
                continue
            parts.append(dict(pos=cc[j],r=np.sqrt(st[j,4]/np.pi),rgb=pct(im,ids==j,5),strength=q[ids==j].max()))
    return np.uint8(np.clip(np.rint(base),0,255)),dict(tone=tone,nose=ndata,accents=parts,cheeks=cheeks,rejected_edge_marks=edge_candidates)
def measure(im,lab,d,iris):
    skin,features=skin_and_marks(im,lab,d)
    eyes=[measure_eye(im,lab,i,iris['iris_'+k]) for i,k in enumerate('RL')]
    brows=[fit_stroke(im,lab==j,True) for j in (4,5)]
    mouth=fit_stroke(im,lab==6,False)
    return skin,dict(skin=features,eyes=eyes,brows=brows,mouth=mouth)
