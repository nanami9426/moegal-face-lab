"""Small geometric oral insert for FaceLab frontal UV1. No reference mesh required."""
import numpy as np
import mapbox_earcut as earcut

def require(c,m):
    if not c: raise ValueError(m)
def smooth(x):
    t=np.clip(x,0,1)
    return t*t*(3-2*t)
def vec(*args):return np.stack(np.broadcast_arrays(*args),-1)
def mix(a,b,t):return a+(b-a)*t

def profile(s,mx,my,w,p):
    # Sample the uncut face in the same physical projection used by xyz().
    # The old painted smile often sits in a narrow geometric groove. Bridge
    # just that groove with a tangent-matched strip before animating the lips.
    from scipy.interpolate import LinearNDInterpolator, RectBivariateSpline
    from scipy.ndimage import gaussian_filter
    width=s.s*w
    origin=s.project(mx,my,0.)[:2]
    xy=(p[:,:2]-origin)/[width,-width]
    take=(np.abs(xy)<1.1).all(1)
    require(take.sum()>60,'Not enough mouth geometry')
    g=np.linspace(-.84,.84,211)
    x,y=np.meshgrid(g,g)
    values=LinearNDInterpolator(xy[take],p[take,2]/width)(x,y)
    have=np.isfinite(values)
    require(np.all(have[(x/.68)**2+((y+.02)/.45)**2<1]),'Incomplete source mouth surface')
    grid=gaussian_filter(np.where(have,values,0.),2.7)/np.maximum(gaussian_filter(have.astype(float),2.7),1.e-9)
    source=RectBivariateSpline(g,g,grid)
    m=s.data['mouth']['poly']
    line=m[0]/w*x*x+m[1]/w*x
    half=.112
    a=line-half;b=line+half
    t=np.clip((y-a)/(2*half),0.,1.)
    ga=source.ev(a,x);gb=source.ev(b,x)
    d0=source.ev(a,x,dx=1);d1=source.ev(b,x,dx=1)
    patch=mix(ga,gb,smooth(t))+2*half*t*(1.-t)*((1.-t)*d0-t*d1)
    weight=smooth((.545-abs(x))/.145)*(abs(y-line)<half)
    grid=gaussian_filter(mix(grid,patch,weight),1.65)
    fit=RectBivariateSpline(g,g,grid)
    def sample(X,Y):
        return width*fit.ev((Y-my)/w,(X-mx)/w)
    def normal(x,y):
        n=vec(-fit.ev(y,x,dy=1),fit.ev(y,x,dx=1),1.)
        return n/np.linalg.norm(n,axis=-1,keepdims=True)
    s.lip_normal=normal
    return sample

def improve_bridge(p,tri):
    # Lawson flips apply to shared edges only. Keep the original border and
    # every support-ring edge intact; remove long, tangential earcut fans.
    def det(a,b,c):
        return (p[b,0]-p[a,0])*(p[c,1]-p[a,1])-(p[b,1]-p[a,1])*(p[c,0]-p[a,0])
    for _ in range(len(tri)):
        seen={};changed=set()
        for i,(a,b,c) in enumerate(tri.tolist()):
            for a,b,c in [(a,b,c),(b,c,a),(c,a,b)]:
                item=seen.get((b,a))
                if not item:
                    seen[a,b]=(i,c)
                    continue
                j,d=item
                if j in changed:continue
                if det(c,a,d)>=-1.e-9 or det(c,d,b)>=-1.e-9:continue
                cot1=np.dot(p[a]-p[c],p[b]-p[c])/abs(det(c,a,b))
                cot2=np.dot(p[a]-p[d],p[b]-p[d])/abs(det(d,a,b))
                if cot1+cot2>=-1.e-8:continue
                tri[i]=[c,a,d];tri[j]=[c,d,b]
                changed.update((i,j));break
        if not changed:break
    return tri

def cut(s):
    m=s.data['mouth'];w=m['span'];mx=m['mid'];my=m['poly'][2]
    p=s.p;t=s.m.triangles(1).astype('i8')
    xy=(s.xy-[mx,my])/w
    physical,rev=np.unique(p,axis=0,return_inverse=True)
    rev=rev.ravel()
    # Find one simple, closed border in the frontal projection, well inside AutoFace.
    for ax,ay in [(.80,.55),(.835,.54),(.88,.60),(.93,.61),(.955,.625)]:
        r=np.linalg.norm((xy+[0,.017])/[ax,ay],axis=1)
        drop=r[t].mean(1)<1
        if drop.sum()<100 or s.limit[t[drop]].any(): continue
        ids=np.unique(t[drop]);part=rev[t[drop]]
        e,n=np.unique(np.sort(np.c_[part.ravel(),np.roll(part,1,axis=1).ravel()],1),axis=0,return_counts=True)
        bd=e[n==1];unique,degree=np.unique(bd,return_counts=True)
        if (degree!=2).any() or len(unique)<16:continue
        neigh={}
        for a,b in bd:
            neigh.setdefault(a,[]).append(b);neigh.setdefault(b,[]).append(a)
        loop=[bd[0,0],bd[0,1]]
        while len(loop)<=len(unique):
            a,b=loop[-2:]
            nxt=next(k for k in neigh[b] if k!=a)
            if nxt==loop[0]:break
            loop.append(nxt)
        if len(loop)!=len(unique):continue
        keep=np.unique(t[~drop]);reps=np.full(len(physical),-1,dtype='i8');reps[rev[keep]]=keep
        bound=reps[loop]
        if (bound<0).any():continue
        center=s.project(mx,my,0.)[:2]
        px=(p[bound,:2]-center)/[w*s.s,-w*s.s]
        if np.linalg.norm((px+[0,.02])/[.631,.365],axis=1).min()<1.03:continue
        # UV1 and front projection must agree here. Refuse folded or hidden borders.
        if np.max(np.linalg.norm(px-xy[bound],axis=1))>.055:continue
        break
    else:raise ValueError('Could not find a single clean lip-patch border. Use the material option for this mesh.')
    remap=np.full(len(p),-1,'i8');remap[keep]=np.arange(len(keep))
    s.keep=keep
    s.bound=remap[bound];s.face_t=remap[t[~drop]]
    s.p=s.p[keep];s.xy=s.xy[keep];s.limit=s.limit[keep]
    for g in [s.attrs[1],s.delta[1]]:
        for k in g:g[k]=g[k][keep]
    s.next=len(keep)
    s.seam_xy=px
    s.oral={'source_cut_count':int(drop.sum()),'source_border_count':len(bound),'mouth_width_mm':w*s.s*1000}
    s.oral_z=profile(s,mx,my,w,p)
    s.oral['profile']='uncut surface + local cubic lip repair'

def build(s):
    m=s.data['mouth'];w=float(m['span']);mx=m['mid'];my=m['poly'][2]
    slope=m['poly'][1]/w*.5;bend=m['poly'][0]/w*.25
    k=w*s.s;z=s.oral_z
    def xyz(x,y,d=0.):
        X=mx+w*x;Y=my+w*y
        return s.project(X,Y,z(X,Y)+d*k)
    # Semantic ratios are a style prior. They are scaled to the actual Tripo mouth.
    # stretch, open height, center shift, curvature, jaw travel / facial width
    pose={'Basis':(1.,.0014,0.,bend,0.),'Joy':(1.028,.074,-.002,bend-.018,.0004),
      'Angry':(.925,.0014,-.063,.013,0.),'Sad':(.922,.0014,-.071,.049,0.),
      'Surprise':(.455,.248,.012,-.019,.0018),
      'Viseme_A':(.665,.374,.036,-.093,.00375),'Viseme_I':(.90,.142,.002,-.093,.0001),
      'Viseme_U':(.342,.180,.022,-.018,.0011),'Viseme_E':(.82,.26,.021,-.113,.0024),
      'Viseme_O':(.447,.336,.041,-.021,.0033),
      'JawOpen':(.87,.435,.071,-.102,.0056),'TongueUp':(1.,.0014,0.,bend,0.)}
    for i,g in enumerate(s.attrs):
        a=(g['POSITION']-xyz(0.,0.))/k
        jaw=smooth((.04-a[:,1])/.73)*smooth((a[:,1]+1.7)/.48)*smooth((1.22-abs(a[:,0]))/.89)*smooth((a[:,2]+1.28)/.78)
        for key,(_,_,_,_,dy) in pose.items():
            if key=='Basis':continue
            s.delta[i][key][:,1]-=dy*s.scale*jaw
            s.delta[i][key][:,2]-=dy*s.scale*.14*jaw

    N=88
    th=np.arange(N)*2*np.pi/N
    u=np.cos(th);v=np.sin(th)
    # Shared ring coordinates, split only at material/UV discontinuities.
    def ring(index):
        lo=np.arange(N)*1+index;hi=lo+N
        return np.vstack([vec(lo,np.roll(lo,-1),np.roll(hi,-1)),vec(lo,np.roll(hi,-1),hi)])
    def uvpatch(x,y):return vec((mx+w*x+.5)/s.W*.5,(my+w*y+.5)/s.W*.5)
    def tone(tile,shade=0.5,side=None):
        a,b=tile%5,tile//5
        return vec((2144+382*a+(u if side is None else side)*60)/4096,(2800+b*345+np.asarray(shade)*255)/4096)
    def part(label,geo,uv,tri,normal=np.array([0.,0.,1.])):
        base=geo['Basis'].reshape(-1,3)
        s.panels.append(dict(part=label,offset=s.next,vertices=len(base),faces=len(tri)))
        s.tri.append(tri+s.next)
        s.next+=len(base)
        s.vs.append((base,uv.reshape(-1,2),np.broadcast_to(normal,base.shape),{n:g.reshape(-1,3)-base for n,g in geo.items() if n!='Basis'}))
    xs=.631*np.cos(th+.115*u);ys=-.050-.38*np.sin(th+.115*u)
    def lips(key):
        stretch,h,cy,b,jaw=pose[key]
        x=.5*stretch*u
        shape=v*(.76+.24*v*v)
        y=cy+slope*u+b*u*u-.5*h*shape
        # exterior and inner loops share parameterization to keep a sealed rim
        push=.010+.015*max(0.,1.-stretch)
        xo=x+.009*u;yo=y-.010*v+(slope+2*b*u)*(.009*u/(.5*stretch))
        inner=xyz(x,y,push+.003*v*min(1.,h/.12))
        outer=xyz(xo,yo,push*.70+.004*v)
        return xo,yo,inner,outer
    rings={key:lips(key) for key in pose}
    # Triangulate the annulus between the retained original border and a regular support loop.
    border=s.seam_xy
    coords=np.vstack([border,np.c_[xs,ys]])
    idx=earcut.triangulate_float64(coords,np.array([len(border),len(coords)],'u4')).reshape(-1,3)
    require(len(idx)==len(coords),'Incomplete annulus triangulation')
    tri=coords[idx];a,b=tri[:,1]-tri[:,0],tri[:,2]-tri[:,0]
    cr=a[:,0]*b[:,1]-a[:,1]*b[:,0]
    require(np.all(np.abs(cr)>1.e-10),'Degenerate bridge')
    idx[cr>0]=idx[cr>0,::-1]
    idx=improve_bridge(coords,idx)
    s.tri.append(np.r_[s.bound,s.next+np.arange(N)][idx])
    s.oral['bridge_triangles']=len(idx)
    # Transition zone follows lip motion, fixed at the outer loop.
    q=np.linspace(0,1,16)[:,None]
    topology=np.vstack([ring(i*N) for i in range(len(q)-1)])
    def untangle(x,y):
        # Project bad triangle areas onto their positive half-spaces. Hold both
        # boundaries fixed. Only the sparse neighbourhood of a fold is changed.
        p=vec(x,y).reshape(-1,2).copy()
        for it in range(550):
            a,b,c=p[topology].transpose(1,0,2)
            det=(b[:,1]-a[:,1])*(c[:,0]-a[:,0])-(b[:,0]-a[:,0])*(c[:,1]-a[:,1])
            bad=np.flatnonzero(det<2.e-6)
            if not len(bad):break
            if it>180 and det.min()>3.e-7:break
            rows=topology[bad]
            A,B,C=p[rows].transpose(1,0,2)
            grad=np.stack([B-C,C-A,A-B],axis=1)[:,:,::-1]*[-1,1]
            grad[(rows<N)|(rows>=len(p)-N)]=0
            norm=(grad**2).sum(axis=(1,2))
            step=grad*((2.1e-6-det[bad])/np.maximum(norm,1.e-16))[:,None,None]
            np.add.at(p,rows.ravel(),step.reshape(-1,2)*.48)
        require(det.min()>0.,'Could not untangle perioral loops')
        return p[:,0].reshape(x.shape),p[:,1].reshape(y.shape)
    def trace(key):
        st,h,cy,b,_=pose[key]
        xo,yo,inner,outer=rings[key]
        a=st*.5+.009
        x=mix(xs,xo,q)
        # A tangent matched cubic keeps the moving corners out of the cheek.
        shift=(slope+2*b*u)*(xs-xo)/a
        y=mix(ys,yo,q)+q*q*(1-q)*(shift-(ys-yo))
        return untangle(x,y)
    def collar(key):
        xo,yo,inner,outer=rings[key]
        x,y=trace(key)
        p=xyz(x,y)+smooth(q)[...,None]*(outer-xyz(xo,yo))
        p[0]=xyz(xs,ys);p[-1]=outer
        return p
    xo,yo=rings['Basis'][:2]
    x0,y0=trace('Basis')
    part('PerioralSkin',{n:collar(n) for n in pose},uvpatch(x0,y0),topology,s.lip_normal(x0,y0).reshape(-1,3))
    part('LipRim',{n:np.stack([outer,inner]) for n,(_,_,inner,outer) in rings.items()},
        np.array([tone(0,.02),tone(0,.94)]),ring(0))
    # The aperture leads to a real recessed bowl. Teeth and tongue are independent closed surfaces.
    def bowl(key):
        st,h,cy,cb,jaw=pose[key];inner=rings[key][2]
        # Follow the opening with the vestibule. Avoid dragging a mouth corner
        # laterally across a wide fixed inner ring as the lips pucker.
        # Keep the initial wall tangent to the mouth when the lips close.
        # A deep expansion from an extremely thin neutral slit used to cross
        # the opposite lip. Follow the slit back before flaring out.
        throat=xyz(.5*st*u,cy+slope*u+cb*u*u-.5*h*v*(.76+.24*v*v)-.016*v,-.029)
        a=xyz((.11+.43*st)*u,cy+slope*u+cb*u*u-(.113+.40*h)*v,-.091)
        b=xyz(.546*u,.014-.301*v,-.21)
        c=xyz(.456*u,.02-.31*v,-.356)
        end=xyz(.315*u,.015-.23*v,-.462)
        return np.vstack([inner,throat,a,b,c,end,xyz(0.,.02,-.49)])
    # Inward-facing oral walls. Cap hidden deep inside the head.
    last=N*5+np.arange(N)
    tris=np.vstack([ring(0),ring(N),ring(2*N),ring(3*N),ring(4*N),vec(last,np.roll(last,-1),6*N)])
    part('OralCavity',{n:bowl(n) for n in pose},np.vstack([*[tone(1,q) for q in [.03,.14,.28,.59,.79,.98]],tone(1,.99,0.)]),tris)
    # Store a closed solid per arch and a tongue with a broad attached base.
    # Every position below is a fraction of the detected neutral mouth width.
    rr=64;nm=19
    lon=np.arange(rr)*2*np.pi/rr
    lat=np.linspace(-np.pi/2,np.pi/2,nm+2)[1:-1,None]
    ax=(np.cos(lat)*np.cos(lon)).ravel()
    ay=(np.cos(lat)*np.sin(lon)).ravel()
    az=np.repeat(np.sin(lat),rr)
    ax=np.r_[ax,0.,0.];ay=np.r_[ay,0.,0.];az=np.r_[az,-1.,1.]
    ta=np.arange(rr)
    tri=[]
    for i in range(nm-1):
        a=i*rr+ta;b=i*rr+np.roll(ta,-1)
        tri.extend([vec(a,a+rr,b+rr),vec(a,b+rr,b)])
    tri.extend([vec(ta,np.roll(ta,-1),nm*rr),vec(ta+(nm-1)*rr,nm*rr+1,np.roll(ta,-1)+(nm-1)*rr)])
    tri=np.vstack(tri)
    def teeth(key):
        st,h,cy,cb,jaw=pose[key]
        # The upper and lower tooth rows are separate closed, curved ribbons.
        # Their edges follow the smile; expose the lower incisors mainly on I.
        edge=-.042-.215*max(h-.14,0.)-.064*ax**2
        if key in ('Angry','Sad'):edge-=.069
        if key=='Viseme_I':edge=.022-.046*ax**2
        if key=='Joy':edge=-.059-.09*ax**2
        # A subdued notch between the front teeth and short canine tips.
        detail=.008*np.exp(-((abs(ax)-.44)/.080)**2)-.0025*np.exp(-(ax/.09)**2)
        upper=xyz(.411*ax,edge-.075+.075*ay+detail,-.085-.076*ax**2+.035*az)
        bottom=.079+.484*h-.045*ax**2
        if key=='Viseme_I':bottom=.024-.046*ax**2
        if key=='Joy':bottom=.067-.085*ax**2
        lower=xyz(.385*ax,bottom+.056+.056*ay,-.078-.069*ax**2+.023*az)
        return np.vstack([upper,lower])
    part('Teeth',{key:teeth(key) for key in pose},np.vstack([tone(2,.52+.45*ay,ax),
         tone(2,.48-.27*ay,ax)]),np.vstack([tri,tri+len(ax)]))
    def tongue(key):
        st,h,cy,cb,jaw=pose[key]
        # Front is +az. The posterior surface flares into the floor and the
        # central underside remains buried slightly below the cavity lining.
        x=.368*ax*(1.-.107*az)
        depth=-.243+.166*az
        roof={'Viseme_A':.026,'Viseme_I':.089,'Viseme_U':.029,'Viseme_E':.024,
              'Viseme_O':.036,'JawOpen':.041,'Joy':.067,'Surprise':.037}.get(key,.056)
        floor=.344+.039*h
        y=mix(roof,floor,.5*(1.+ay))+.020*ax**2+.012*az
        if key=='TongueUp':
            # Curl the apex and dorsal surface only. The fixed broad root and
            # ventral surface keep the animated tongue in contact with the floor.
            tip=smooth((az+.65)/1.26)*(1.-.86*ax**2)
            lift=tip*(1.-smooth((ay+.08)/.86))
            y-=.144*lift
        return xyz(x,y,depth)
    part('Tongue',{key:tongue(key) for key in pose},tone(3,.07+.79*(.5+.5*ay)+.14*ax**2,ax),tri)
    s.oral.update(teeth_arch_count=2,tongue_style='broad root, articulated apex')
    s.oral.update(depth_mm=.49*k*1000,rim_vertices=N,control_names=[a for a in pose if a!='Basis'])

def colors(img,ink):
    from PIL import Image
    import numpy as np
    swatches=[(np.asarray(ink)*.97+[16,15,6],np.asarray(ink)*.72),
      ([112,32,59],[55,13,31]),([254,226,219],[255,251,242]),([255,143,161],[185,69,98])]
    for i,(a,b) in enumerate(swatches):
        fade=np.clip(np.arange(-16,275)/255,0,1)
        col=mix(np.array(a)[None,:],np.array(b)[None,:],fade[:,None])
        tile=Image.fromarray(np.tile(np.uint8(np.clip(col,0,255))[:,None,:],(1,175,1)))
        img.paste(tile,(2144+382*i-87,2784))




