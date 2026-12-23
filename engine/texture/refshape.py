"""Transfer eye profiles from a frontal drawing to an aligned GLB. No reference pixels are pasted."""
from pathlib import Path
import sys,json
import numpy as np, cv2
from scipy.interpolate import PchipInterpolator as Cubic
from scipy.ndimage import gaussian_filter1d
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'partition'))
from detector.detect import detect

def profile(photo,points,sg):
    # Orient each eye in the temporal -> nasal direction.
    p=points.copy()
    if sg<0:p=p[[2,1,0,5,4,3]]
    x0=p[0,0]; w=abs(p[2,0]-x0)
    upper=p[:3,1];bottom=np.median(p[3:,1])
    h=bottom-upper[1]
    if not (w>30 and .35<h/w<1.12):raise ValueError('The supplied frontal image needs two open, resolved eyes')
    g=photo[:,:,1]
    # Trace the upward-facing edge of the dark upper ink relative to the landmarks.
    # Use normalized abscissae so no character-specific coordinates are used.
    middle=abs((p[1,0]-x0)/w)
    u=np.linspace(0,1,81)
    prior=Cubic([0,middle,1],upper)(u)
    cols=np.clip(np.rint(x0+sg*w*u).astype(int),0,g.shape[1]-1)
    ys=np.arange(-int(.41*h),int(.12*h)+1)
    y=np.clip(np.rint(prior[:,None]+ys).astype(int),0,g.shape[0]-1)
    dark=g[y,cols[:,None]]<124
    ok=dark.any(1)
    ridge=prior+ys[dark.argmax(1)]
    if ok.mean()<.62:raise ValueError('Insufficient lash support in reference image')
    # Ignore isolated spikes and flyaway strands.
    ridge=gaussian_filter1d(np.interp(u,u[ok],ridge[ok]),2.4)
    core=(u>.25)&(u<.75)
    thick=np.clip(np.median(prior[core]-ridge[core]),.10*w,.169*w)
    top=np.quantile(ridge[core],.075)+thick*.88
    top=np.clip(top,upper[1]-.06*w,upper[1]+.02*w)
    heights=bottom-top
    # Refine the nasal edge from rows of near-white sclera, separate from warm skin.
    yy=np.arange(round(top+.28*heights),round(top+.79*heights))
    xx=np.arange(round(w*.75),round(1.16*w))*sg+round(x0)
    bgr=photo[yy[:,None],xx].astype(float)
    b,gg,r=np.moveaxis(bgr,2,0)
    white=(b>192)&(gg>180)&(r-b<23)&(r-gg<27)
    right=np.where(white,np.arange(len(xx))+round(w*.75),0).max(1)
    width=np.clip(np.median(right[right>0])+1 if right.any() else w,.96*w,1.06*w)
    # Interior glints are never used as corners. A narrow upper lash is rounded into the nasal edge.
    inside=np.clip((upper[2]-top)/heights,.2,.42)
    outside=np.clip((upper[0]-top)/heights,.40,.67)
    cap=np.clip(middle+.165,.55,.65)
    x=np.array([0,.048,.14,.27,.42,cap,.76,.88,.965,1])
    # Landmark constraints plus the smooth envelope of the observed ink.
    base=Cubic([0,.22,cap,.835,.97,1],[outside,.167,0,inside*.41,inside,inside+.168])(x)
    observe=(np.interp(x,u,ridge)+thick-top)/heights
    usable=np.clip(np.minimum(x,1-x)*4,0,1)
    high=base+np.clip(observe-base,-.09,.09)*usable*.47
    high[:2]=[outside,outside*.783]
    high[-2:]=[inside+.028,inside+.185]
    # Preserve the flat termination at the iris base. Use lower landmark width.
    end=np.clip(abs(p[-1,0]-x0)/width,.75,.818)
    start=np.clip(abs(p[3,0]-x0)/width,.18,.34)
    lowx=[0,.04,start*.70,start,.45,.65,end,.9,.966,.99,1.]
    lowy=[outside,outside+.105,.86,.96,1.,.999,.978,.878,.717,.612,high[-1]]
    return dict(x=x,top=high,lx=lowx,low=lowy,origin=x0,width=width,top_px=top,bottom_px=bottom,
        midx=x0+sg*.55*width,thickness=thick,support=ok.mean(),tip=inside,corner=outside)
def fit(data,ref,out):
    det=detect(ref)
    points=np.array(det['points'])
    if det['score']<.7 or min(points[11:23,2])<.52:raise ValueError('Weak eye evidence in front drawing')
    photo=cv2.imdecode(np.fromfile(ref,'u1'),cv2.IMREAD_COLOR)
    fits=[profile(photo,points[q:q+6,:2],s) for q,s in [(11,1),(17,-1)]]
    rw=np.array([f['width'] for f in fits])
    if rw.min()/rw.max()<.84:raise ValueError('Use a centered front view, both eyes visible')
    # Align normalized contours to the character's own fitted iris pair.
    eyes=data['eyes']
    centers=np.array([e['center'] for e in eyes])
    D=centers[1,0]-centers[0,0]
    dref=fits[1]['midx']-fits[0]['midx']
    if not 1.54<dref/rw.mean()<2.85:raise ValueError('Uncertain eye separation in the drawing')
    scale=D/dref
    for i,e in enumerate(eyes):
        s=e['direction'];f=fits[i];peer=fits[1-i]
        # Include the anti-aliased edge on each side, bounded by the measured ink.
        w=scale*(.73*f['width']+.27*peer['width']+.19*f['thickness'])
        h=scale*(f['bottom_px']-f['top_px'])
        if not .75<w/e['span']<1.42:raise ValueError('Reference and mesh proportions disagree')
        iris=e['rad']; cy=centers[i,1]*.62+centers[:,1].mean()*.38
        # Centre the crop slightly below mid-height as measured on open anime eyes.
        y=cy-.505*h
        e.update(origin=centers[i,0]-.557*s*w,span=w,height=h,thickness=scale*f['thickness'],
                 center=[centers[i,0],cy],pupil=[centers[i,0],cy],ref_shape=dict(
                 x=f['x'],upper=y+h*f['top'],lx=f['lx'],lower=y+h*np.array(f['low']),fold=scale*f['thickness']*1.8))
    out.write_text(json.dumps(dict(input_sha256=det['image_sha256'],detector=det['score'],landmarks=points[11:23],ref=fits,scale=scale),
           indent=2,default=lambda a:a.tolist()),encoding='utf8')
def bounds(e):
    q=e['ref_shape']
    a=Cubic(q['x'],q['upper'])
    b=Cubic(q['lx'],q['lower'])
    h=e['height'];w=e['span']
    def top(u):
        t=np.clip(u,0,1)
        return a(t)+w*np.minimum(0,u)*.125+np.maximum(u-1,0)*w*.08
    def lower(u):return np.maximum(top(u),b(np.clip(u,0,1)))
    def closed(u):
        t=np.clip(u,0,1)
        return a(0)*(1-t)+a(1)*t+h*(.115+.164*np.sin(t*np.pi))+w*np.minimum(0,u)*.23
    def fold(u):return .52*(closed(u)-top(u))+.2*q['fold']
    return top,lower,closed,fold

def ink_profile(e,top,lower,X,ink,bands,rim,skin,blink):
    from eye_layers import mix,polygon,ribbon,soft_line,strip,ellipse
    w=e['span'];h=e['height']; t=e['thickness']*(1-.56*blink)
    main=mix(ink,rim,.21)
    dark=mix(main,rim,.57)
    lx=np.array([-.171,-.125,-.066,0,.13,.32,.53,.74,.88,.97,1.018])
    ux=Cubic(lx,[.08,.269,.635,1.125,.996,.85,.863,.70,.49,.225,.01])
    bx=Cubic(lx,[.08,.003,-.17,-.23,-.033,-.003,-.007,-.012,.003,.056,.01])
    u=np.linspace(-.171,1.018,206)
    # The nasal end tapers above the exposed aperture, with no downward hook.
    nasal=np.clip((u-.78)/.238,0,1)
    smooth=top(.78)+(top(.975)-top(.78))*nasal**1.43
    anchor=np.where(u<.78,top(u),smooth)
    hi=anchor-t*ux(u)
    lo=anchor-t*bx(u)+np.maximum(0,top(u)-anchor)*np.clip((1.01-u)/.09,0,1)
    lash=polygon(strip(X(u),hi,lo),dark)
    g=np.sin(np.linspace(0,np.pi,len(u)))**.36
    lash+=polygon(strip(X(u),hi+.105*g*(lo-hi),lo-.144*g*(lo-hi)),mix(main,bands[0],.22),.87)
    for p,length,high in [(.057,.092,.49),(.227,.065,.42),(.564,.047,.399)]:
        yy=top(p)-t*ux(p)
        z=np.linspace(0,1,18)
        pt=X(p-length*z)
        y=yy+t*.152-t*high*z**1.9
        lash+=polygon(strip(pt,y-t*.137*(1-z),y+t*.26*(1-z)**.55),dark)
    for left,right in [(.08,.25),(.31,.63)]:
        z=np.linspace(0,1,55);v=left+(right-left)*z
        lash+=ribbon(X(v),top(v)-t*.59,t*.132*np.sin(z*np.pi),bands[2],.32)
    z=np.linspace(0,1,62);v=.586+z*.431
    lash+=ribbon(X(v),np.interp(v,u,hi)-z**1.8*t*.49,t*.102*np.sin(z*np.pi)**.52,dark,.92)
    v=.158*z**1.23
    outer=soft_line(X(v),lower(v),t*.544*(1-z)**1.18*(1-blink),main,.98)
    v=.282+.588*z
    wid=.086*t*np.sin(z*np.pi)**.6*(1-blink)
    outer+=ribbon(X(v),lower(v)-.025*t,wid,mix(main,rim,.24),.86)
    outer+=ellipse(X(.235),lower(.235),w*.018,w*.012,main,.90*(1-blink))
    outer+=ellipse(X(.848),lower(.848),w*.020,w*.009,main,.79*(1-blink))
    v=np.linspace(.037,.98,100)
    q=np.linspace(0,1,100)
    curve=top(.54)-t*1.51+(.50-q)**2*t*2.64
    crease=ribbon(X(v),curve,t*.089*np.sin(q*np.pi)**.7,mix(bands[3],main,.48),.58*(1-blink*.76))
    return lash,outer,crease
