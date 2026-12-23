"""FaceLab geometric expression generator. Input: a neutral two-material game GLB and its own texture layers."""
import numpy as np
import argparse,json,hashlib,copy,sys
import oral,lid_detail
from pathlib import Path
from PIL import Image
from scipy.ndimage import gaussian_filter1d
from scipy.optimize import least_squares
from rig.build import Model,Writer
NAMES=['Blink_R','Blink_L','HappyEyes','Joy','Angry','Sad','Surprise',
       'Viseme_A','Viseme_I','Viseme_U','Viseme_E','Viseme_O',
       'LookLeft','LookRight','LookUp','LookDown','IrisSmall','IrisLarge','JawOpen','TongueUp']
MOODS=('Joy','Angry','Sad','Surprise')
NAMES+= [name+part for name in MOODS for part in ('Brow','Lid_R','Lid_L','Mouth')] + ['BlinkMid_R','BlinkMid_L']
def require(c,m):
    if not c:raise ValueError(m)
def read(p):return json.loads(p.read_bytes())
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def smooth(v):
    v=np.clip(v,0.,1.)
    return v*v*(3-2*v)
def norm(x):return x/np.linalg.norm(x,axis=-1,keepdims=True).clip(1e-10)
def stack(x,y,z):return np.stack(np.broadcast_arrays(x,y,z),axis=-1)
def keys(p):return np.ascontiguousarray(p).view(np.dtype((np.void,12))).ravel()
def mix(a,b,t):return a+(b-a)*t
def compose(tex,skin,names,size=2048):
    im=skin.convert('RGBA').resize((size,size),Image.Resampling.LANCZOS)
    for name in names:
        with Image.open(tex/'layers'/(name+'.png')) as layer:
            im.alpha_composite(layer.convert('RGBA').resize((size,size),Image.Resampling.LANCZOS))
    return im.convert('RGB')
def atlas(tex,meta,data,shallow):
    # UV1 quadrants: resting skin plus brows, eyelid artwork, iris plane, lip/cavity.
    s=2048
    background=Image.open(tex/'Skin.png')
    base=compose(tex,background,[k for k in meta['order'] if k in ['nose','beauty_spot','R_blush','L_blush']])
    origin=base
    lids=background.convert('RGB').resize((s,s))
    white=Image.new('RGB',(s,s),tuple(np.rint(np.mean([eye['sclera'] for eye in data['eyes']],axis=0)).astype(int)))
    iris=compose(tex,white,[k for k in meta['order'] if k.endswith(('_iris','_iris_detail','_pupil','_highlights'))])
    out=Image.new('RGB',(4096,4096),(125,43,64))
    out.paste(origin,(0,0));out.paste(lids,(s,0));out.paste(iris,(0,s))
    yy,xx=np.mgrid[0:512,0:1024]
    u=xx/1023*2-1;v=yy/511
    ink=np.array(data['mouth']['rgb'])
    tongue=smooth((v-.655-.33*u*u)*120)[:,:,None]
    col=mix(np.array([81,21,41])+v[:,:,None]*[57,29,29],np.array([237,138,151])-u[:,:,None]**2*[45,20,24],tongue)
    col=mix(col,np.array([255,240,227]),(smooth((.155-.31*u*u-v)*140)*smooth((.65-abs(u))*15))[:,:,None])
    if shallow:out.paste(Image.fromarray(np.uint8(np.clip(col,0,255))),(2096,2100))
    out.paste(tuple(np.round(ink).astype(int)),(3200,2100,3500,2400))
    oral.colors(out,ink)
    out.paste(tuple(np.rint(np.mean([b['rgb'] for b in data['brows']],axis=0)*.89+np.array([25,16,13])).astype(int)),(3100,3200,3490,3490))
    return out

def face_layers(tex,m):
    info=read(tex/'layers/manifest.json');data=read(tex/'parameters.json')
    w=info['viewBox'][2]
    require(w==info['viewBox'][3] and len(data['eyes'])==2,'Unexpected layer geometry')
    original=m.g['materials'][1]['pbrMetallicRoughness']['baseColorTexture']['index']
    buf=m.view(m.g['images'][m.g['textures'][original]['source']]['bufferView'])
    require(hashlib.sha256(buf).hexdigest()==sha(tex/'Face.png'),'Neutral game mesh and layers do not match. Build layers for this character first.')
    return info,data,float(w)

class Builder:
    def __init__(self,src,tex):
        m=self.m=Model(src)
        require(len(m.prims)==2 and [m.g['materials'][p['material']]['name'] for p in m.prims]==['AutoBody','AutoFace'] and not any('targets' in p for p in m.prims),'Expected neutral FaceLab GLB with two primitives and no existing targets')
        self.meta,self.data,self.W=face_layers(tex,m);self.tex=tex
        self.head=[m.g['nodes'][j]['name'] for j in m.g['skins'][0]['joints']].index('Head')
        self.attrs=[{k:m.vertices(i,k).copy() for k in part['attributes']} for i,part in enumerate(m.prims)]
        self.delta=[{name:np.zeros_like(g['POSITION']) for name in NAMES} for g in self.attrs]
        self.vs=[];self.tri=[];self.panels=[]
        f=self.attrs[1];p=self.p=f['POSITION'].astype(float)
        self.xy=f['TEXCOORD_1'].astype(float)*self.W-.5
        base=np.c_[self.xy,np.ones(len(p))]
        B=np.linalg.lstsq(base,p[:,:2],rcond=None)[0];good=np.linalg.norm(base@B-p[:,:2],axis=1)<np.ptp(p[:,0])*.002
        self.B=np.linalg.lstsq(base[good],p[good,:2],rcond=None)[0]
        self.s=float((self.B[0,0]-self.B[1,1])*.5)
        require(self.s>0 and good.mean()>.67,'Expected frontal UV1 projection')
        self.limit=np.isin(keys(f['POSITION']),keys(self.attrs[0]['POSITION']))
        self.next=len(p)
        self.scale=np.ptp(p[:,0]);self.eyeD=abs(np.diff([e['center'][0] for e in self.data['eyes']])[0])
        require(.17*self.W<self.eyeD<.61*self.W,'Eye placement outside supported range')
        self.stats={}; self.strips=[]
    def surface(self,center,span,kind):
        # Smooth ruled depth surface; vertical motion follows the actual profile slope.
        x,y=center;px,py=self.xy.T
        a,b=(px-x)/span,(py-y)/span
        ok=(abs(a)<.68)&(abs(b)<(.72 if kind=='eye' else .45))
        require(ok.sum()>30,'Sparse feature surface')
        A=np.stack([np.ones_like(a),a,b,a*a,a*b],axis=1)[ok]
        z=self.p[ok,2]
        k=least_squares(lambda k:A@k-z,np.linalg.lstsq(A,z,rcond=None)[0],loss='soft_l1',f_scale=self.s*8).x
        def zfn(X,Y):
            u=(X-x)/span;v=(Y-y)/span
            return k[0]+u*(k[1]+u*k[3])+v*(k[2]+u*k[4])
        return zfn
    def project(self,x,y,depth):
        X=x*self.B[0,0]+y*self.B[1,0]+self.B[2,0]
        Y=x*self.B[0,1]+y*self.B[1,1]+self.B[2,1]
        return stack(X,Y,depth)
    def panel(self,tag,coord,uv,targets,normal):
        rows,cols=coord.shape[:2]
        arr=np.arange(rows*cols,dtype='i8').reshape(rows,cols)+self.next
        a,b,c,d=arr[:-1,:-1],arr[:-1,1:],arr[1:,:-1],arr[1:,1:]
        tr=np.vstack([stack(a,c,b).reshape(-1,3),stack(b,c,d).reshape(-1,3)])
        if coord[0,-1,0]<coord[0,0,0]:tr=tr[:,::-1]
        self.tri.append(tr)
        v=coord.reshape(-1,3)
        self.panels.append(dict(part=tag,offset=self.next,vertices=len(v),faces=len(tr)))
        self.next+=len(v)
        self.vs.append((v,uv.reshape(-1,2),np.broadcast_to(normal,coord.shape).reshape(-1,3),{k:a.reshape(-1,3)-v for k,a in targets.items()}))
    def eye(self,idx):
        side='RL'[idx];e=self.data['eyes'][idx]
        direction=e['direction'];h=e['height'];w=e['span'];x0=e['origin'];xc=x0+direction*w*.5
        report=self.meta['eyes'][side]
        # Use the actual raster aperture, including eyes fitted without a drawing.
        mask=np.asarray(Image.open(self.tex/'layers'/(side+'_mask.png')).convert('RGBA'))[:,:,3]
        sy,sx=np.nonzero(mask>100);size=mask.shape[0]/self.W
        top=np.full(mask.shape[1],mask.shape[0]);bot=np.zeros_like(top)
        np.minimum.at(top,sx,sy);np.maximum.at(bot,sx,sy)
        hit=np.where(top<bot)[0];xx=(hit+.5)/size-.5
        ll,rr=xx[0],xx[-1];w=rr-ll;xc=(ll+rr)*.5
        up=(top[hit]+.1)/size-.5;low=(bot[hit]+.9)/size-.5
        yc=(min(up)+max(low))*.5;h=max(low)-min(up)
        require(.20<h/w<1.1 and len(hit)>60,'Unsupported eye aperture')
        zfn=self.surface([xc,yc],w,'eye')
        def edges(x):
            return np.interp(x,xx,up),np.interp(x,xx,low)
        def closed(x):
            if 'runtime' in report:
                run=report['runtime'];order=np.argsort(run['x'])
                return np.interp(x,np.array(run['x'])[order],np.array(run['closed'])[order])
            t=np.clip((x-ll)/w,0,1)
            return mix(up[0],up[-1],t)+h*(.17+.15*np.sin(np.pi*t))
        # The original fused portrait has ridged lashes. Limit only contact depth
        # beneath the animated shell, leaving the original face perimeter fixed.
        px,py=self.xy.T
        ex=(px-xc)/w;ey=(py-yc)/h
        mask=smooth((.82-abs(ex))/.22)*smooth((1.10-abs(ey))/.39)*(~self.limit)
        zbase=zfn(px,py)
        self.p[:,2]=mix(self.p[:,2],zbase-.022*w*self.s,.974*mask)
        dvalue=self.s*w
        # A separate narrow brow follows the measured arc under the fringe.
        b=self.data['brows'][idx]
        q=np.linspace(-.5,.5,69)[None,:]
        # Retain measured asymmetry. If bangs break one detection, gently
        # pull the two outer tails toward a common span, keeping inner heads.
        lengths=np.array([v['span'] for v in self.data['brows']])
        ratio=max(lengths)/min(lengths)
        balance=.78*smooth((ratio-1.12)/.43)
        span=mix(b['span'],np.mean(lengths),balance)
        browmid=b['mid']+.42*direction*(b['span']-span)
        roof=self.surface([browmid,b['poly'][-1]],w*.76,'brow')
        bx=browmid+q*span
        rows=np.linspace(-.5,.5,5)[:,None]
        inner=direction*q
        profile=np.maximum(.002,1.-4*q*q)**.63*(1.+.53*inner)
        width=b['width']*.727
        by=np.polyval(b['poly'],q)+rows*width*profile
        # Fit to the actual forehead. A least-squares plane alone can cross
        # local ridges, breaking up narrow eyebrows at the tail.
        from scipy.interpolate import LinearNDInterpolator
        patch=(np.abs(px-browmid)<.9*w)&(np.abs(py-b['poly'][-1])<.74*w)
        local=LinearNDInterpolator(self.xy[patch],self.p[patch,2])
        def brow(y):
            z=roof(bx,y)
            true=local(*np.broadcast_arrays(bx,y))
            true=np.where(np.isfinite(true),true,z)
            actual=gaussian_filter1d(true,1.5,axis=1)
            return self.project(bx,y,np.maximum(actual+.026*w*self.s,true+.019*w*self.s))
        poses={}
        # Inner brow and tail follow different arcs, and never inherit a blink.
        arc_b=np.maximum(0.,1.-4*q*q)
        for key,rise,slope,bend in [('Joy',.042,.016,.019),('Angry',-.060,-.235,-.018),('Sad',-.010,.206,-.017),('Surprise',.105,.032,.044)]:
            cue=(rise+slope*inner+bend*arc_b)*h
            poses[key]=brow(by-cue)
        # Separate tint per brow, gently feathered toward the tapered ends.
        bx0=2600;by0=3400+idx*144
        buv=stack((bx0+412*q)/4096,(by0+88*rows)/4096,0.)[...,:2]
        bxx=np.linspace(-.548,.548,452)[None,:]
        byy=np.linspace(-.67,.67,118)[:,None]
        col=np.asarray(b['rgb'])*.88+np.array([21,15,14])
        fade=.12*(2*bxx)**2+.045*byy
        img=col+fade[...,None]*(np.array([239,186,171])-col)
        self.strips.append((Image.fromarray(np.uint8(np.clip(img,0,255))),(bx0-226,by0-59)))
        self.panel(side+'_Brow',brow(by),buv,poses,np.array([0.,0.,1.]))
        n=norm(np.array([-.18 if idx==0 else .18,0.,1.]))
        def pos(x,y,layer):
            return self.project(x,y,zfn(x,y)+layer*dvalue)
        def texture(x,y,k):
            return np.stack(np.broadcast_arrays((x+.5)/self.W*.5+(k==1)*.5,(y+.5)/self.W*.5+(k==2)*.5),axis=-1)
        # The sclera and iris stay round as the upper and lower lids slide in front.
        x=np.linspace(ll,rr,65)[None,:]
        u=(x-ll)/w
        top,bot=edges(x)
        v=np.linspace(0,1,29)[:,None]
        y=mix(top-.036*h,bot+.036*h,v)
        gaze={}
        gx,gy=report['center']
        for k,dx,dy,size in [('LookLeft',-.10,0,0),('LookRight',.10,0,0),('LookUp',0,-.117,0),('LookDown',0,.11,0),('IrisSmall',0,0,-.14),('IrisLarge',0,0,.10)]:
            xx1=x+(dx*w+(x-gx)*size)*smooth(np.minimum(u,1-u)/.29)
            yy1=y+(dy+(v-.5)*size)*(bot-top)*smooth(np.minimum(v,1-v)/.35)*smooth(np.minimum(u,1-u)/.21)
            gaze[k]=pos(xx1,yy1,.000)
        self.panel(side+'_Eye',pos(x,y,0.),texture(x,y,2),gaze,n)
        for upper in (True,False):
            # Preserve the tips of the original lashes outside the eye opening.
            t=np.r_[np.linspace(-.210,0,10,endpoint=False),np.linspace(0,1,65),np.linspace(1,1.10,6)[1:]]
            x=(ll+w*t if direction>0 else rr-w*t)[None,:]
            top,bot=edges(x);c=closed(x)
            outside=smooth((np.maximum(-t,t-1))/.080)[None,:]
            end=mix(top,bot,.5)
            rim=(top+.004*h if upper else bot-.004*h)
            rim=mix(rim,end,outside)
            # Both moving panels meet at the lateral canthus. Preserve every
            # measured aperture sample except the antialiased terminal column.
            tip=smooth((.012-t[None,:])/.012)
            rim=mix(rim,end+(.008 if upper else -.008)*h,tip)
            # Lid bands carry original eyelash colour but use their own geometry.
            limits=np.r_[np.linspace(0,.59,7),np.linspace(.63,1,9)][:,None]
            width=.69 if upper else .21
            sign=-1 if upper else 1
            t0=(1-limits if upper else limits)
            y=rim+sign*width*h*t0
            aa=np.clip((x-ll)/w,0.,1.);arc=np.sin(np.pi*aa)
            normal=pos(x,y,.012 if upper else .006)
            targets={}
            for key in ['Blink_'+side,'HappyEyes','Joy','Angry','Sad','Surprise']:
                if key.startswith('Blink') or key=='HappyEyes':
                    full=c if key!='HappyEyes' else yc+h*(.175-.295*arc)
                    ny=full+(.023 if upper else -.023)*h
                    factor=(.365 if key.startswith('Blink') else .32) if upper else .215
                else:
                    centre=direction*(aa-.50)
                    if key=='Joy':dy=(-.012 if upper else -.108)*h*arc
                    if key=='Angry':dy=(.162*centre+(.041 if upper else -.035)*arc)*h
                    if key=='Sad':dy=(-.137*centre+(.06 if upper else -.034)*arc)*h
                    if key=='Surprise':dy=(-.023 if upper else .014)*h*arc
                    ny=rim+dy;factor=1.
                # Keep the outer edge fixed in the eyelid's skin. Compress the
                # ink near the closing edge, never the whole moving skin panel.
                anchor=(np.minimum(top,c)-.75*h) if upper else (np.maximum(bot,c)+.21*h)
                if key.startswith('Blink') or key=='HappyEyes':
                    if not upper:anchor=np.maximum(anchor,ny+.245*h)
                    tail=smooth((t0-.625)/.375)
                    new=mix(ny+sign*width*h*t0*factor,anchor,tail)
                else:new=y+(ny-rim)*(1.-smooth(t0))
                targets[key]=pos(x,new,.012 if upper else .006)
            # Additive mid-blink correction. The lid follows a shallow curved
            # trajectory; keep the lash volume until the final part of closure.
            # b * Blink + 4*b*(1-b) * BlinkMid. Endpoints stay exact.
            # Both rims follow a common arc, so their relative gap is monotone.
            # The rim and the lash roots travel together; taper toward skin.
            arc2=arc**1.45
            shell=1.-smooth((t0-.37)/.61)
            lift=(.058 if upper else .048)*arc2
            support=(.071 if upper else .03)*width*t0*arc
            correction=(-lift+sign*support)*h*shell
            bulge=.0058*dvalue*arc*shell
            targets['BlinkMid_'+side]=pos(x,y+correction,.012 if upper else .006)+stack(0.,0.,bulge)
            eyelid_uv,tile,metrics=lid_detail.generate(self.tex,side,self.W,e,upper,x,rim,t,t0,h)
            self.strips.append(tile)
            if upper:fold_notes=metrics
            self.panel(side+('_Upper' if upper else '_Lower'),normal,eyelid_uv,targets,n)
        self.stats[side]=dict(xc=xc,yc=yc,span=w,height=h,brow_span=span,brow_base=b['span'],detail=fold_notes)
    def mouth(self):
        m=self.data['mouth'];w=float(m['span']);xc=m['mid'];yc=m['poly'][2]
        q1=m['poly'][1]/w*.5;curve=m['poly'][0]/w*.25
        zfn=self.surface([xc,yc],w,'mouth')
        px,py=self.xy.T
        # Compact skin deformation and a shallow inset below the movable rim.
        fade=smooth((.76-abs(px-xc)/w)/.21)*smooth((.52-abs(py-yc)/w)/.23)*(~self.limit)
        self.p[:,2]=mix(self.p[:,2],zfn(px,py)-w*self.s*.042,fade)
        # Ratios relative to detected mouth width. Small chin motion follows the FBX study.
        poses={'Basis':(1.,.001,0.,curve,0.),'Joy':(1.036,.073,-.001,curve-.038,.01),
           'Angry':(.915,.001,-.074,.012,0.),'Sad':(.905,.001,-.077,.054,0.),
           'Surprise':(.40,.29,.021,-.012,.05),
           'Viseme_A':(.675,.405,.050,-.091,.082),'Viseme_I':(.918,.135,-.006,-.100,0.),
           'Viseme_U':(.315,.206,.031,-.024,.030),'Viseme_E':(.835,.286,.020,-.117,.055),
           'Viseme_O':(.435,.375,.053,-.017,.075)}
        u=np.linspace(-1,1,63)[None,:];v=np.linspace(0,1,15)[:,None]
        radius=np.maximum(.002,1.-u*u)
        def grid(name):
            stretch,gap,cy,bend,drop=poses[name]
            r=np.sqrt(radius)*(.68+.32*radius)
            x=xc+.5*w*u*stretch
            mid=yc+w*(cy+q1*u+bend*u*u)
            wide=np.maximum(.0015,(m['width']/w)*.86*np.minimum(1,radius**.46*1.65))
            # Slight residual separation prevents degenerate neutral triangles.
            width=np.maximum(.00095,gap*r)
            y=mid+w*((v-.5)*width)
            depth=zfn(x,y)+w*self.s*(.005-.023*4*v*(1-v)*r)
            cavity=self.project(x,y,depth)
            rim=[]
            for sign in [-1,1]:
                a=np.linspace(0,1,4)[:,None]
                lip=mid+w*(sign*.5*width+sign*wide*.53*(a if sign==1 else 1-a))
                rim.append(self.project(x,lip,zfn(x,lip)+w*self.s*.005))
            return [cavity,*rim]
        variants={k:grid(k) for k in poses}
        for i,k in enumerate(['Cavity','LipUpper','LipLower']):
            pts=variants['Basis'][i]
            if i==0:uv=stack((2096.5+511.5*(u+1))/4096,(2100.5+511*v)/4096,0)[...,:2]
            else:uv=stack((3320+100*u)/4096,(2190+np.linspace(0,85,4)[:,None])/4096,0)[...,:2]
            self.panel(k,pts,uv,{j:g[i] for j,g in variants.items() if j!='Basis'},np.array([0.,0.,1.]))
        for i,g in enumerate(self.attrs):
            p=g['POSITION']
            center=self.project(xc,yc,zfn(xc,yc))
            a=(p-center)/(self.s*w)
            jaw=smooth((.05-a[:,1])/.79)*smooth((a[:,1]+1.62)/.52)*smooth((1.13-abs(a[:,0]))/.85)*smooth((a[:,2]+1.18)/.69)
            skin=smooth((.75-abs(a[:,0]))/.39)*smooth((.49-abs(a[:,1]))/.33)*smooth((a[:,2]+.63)/.32)
            for key,(stretch,gap,cy,bend,drop) in poses.items():
                if key=='Basis':continue
                dy=-drop*self.scale*.047*jaw
                self.delta[i][key][:,1]+=dy
                self.delta[i][key][:,2]-=(self.scale*.008*drop)*jaw
                if i==1:
                    area=skin*(~self.limit)
                    # Keep the cavity visible, support cheeks and surrounding tissue.
                    self.delta[i][key][:,1]-=w*self.s*(cy+(bend-curve)*np.minimum(1.,4*a[:,0]**2))*.24*area
                    self.delta[i][key][:,0]+=a[:,0]*(stretch-1)*w*self.s*.10*area
    def build(self,out,shallow=False):
        self.face_t=self.m.triangles(1)
        self.oral={'style':'shallow'}
        if not shallow:oral.cut(self)
        self.eye(0);self.eye(1)
        if shallow:self.mouth()
        else:oral.build(self)
        f=self.attrs[1]
        f['POSITION']=self.p.astype('f4')
        f['TEXCOORD_1']*=.5
        self.orig=len(f['POSITION'])
        for v,uv,n,disp in self.vs:
            count=len(v)
            for k,arr in f.items():
                if k=='POSITION':a=v
                elif k=='NORMAL':a=n
                elif k in ('TEXCOORD_0','TEXCOORD_1'):a=uv
                elif k=='WEIGHTS_0':a=np.tile([1,0,0,0],(count,1))
                elif k=='JOINTS_0':a=np.tile([self.head,0,0,0],(count,1))
                else:raise ValueError(k)
                f[k]=np.vstack([arr,np.asarray(a,dtype=arr.dtype)])
            for name,arr in self.delta[1].items():
                self.delta[1][name]=np.vstack([arr,np.asarray(disp.get(name,np.zeros_like(v)),dtype='f4')])
        # Split authored mood deltas by disjoint support. Each four-way sum
        # reconstructs its original target point for point. Jaw skin moves
        # with the Mouth segment, including vertices on the body primitive.
        parts={'R_Brow':'Brow','L_Brow':'Brow','R_Upper':'Lid_R','L_Upper':'Lid_L',
               'R_Lower':'Lid_R','L_Lower':'Lid_L'}
        for mood in MOODS:
            self.delta[0][mood+'Mouth'][:]=self.delta[0][mood]
            shape=self.delta[1]
            shape[mood+'Mouth'][:]=shape[mood]
            for panel in self.panels:
                kind=parts.get(panel['part'])
                if not kind: continue
                j=panel['offset'];span=slice(j,j+panel['vertices'])
                shape[mood+kind][span]=shape[mood][span]
                shape[mood+'Mouth'][span]=0.
            require(np.array_equal(shape[mood],sum(shape[mood+k] for k in ('Brow','Lid_R','Lid_L','Mouth'))),'Mood decomposition failed: '+mood)
        out.mkdir(parents=True,exist_ok=False)
        atl=atlas(self.tex,self.meta,self.data,shallow)
        for tile,offset in self.strips:atl.paste(tile,offset)
        atl.save(out/'AutoFace.png',compress_level=3)
        writer=Writer(self.m,self.m)
        target=writer.g['materials'][1]['pbrMetallicRoughness']['baseColorTexture']['index']
        image=writer.g['images'][writer.g['textures'][target]['source']]
        # Reuse the neutral image slot, without duplicating embedded texture bytes.
        ix=image['bufferView'];view=writer.g['bufferViews'][ix]
        require(ix==len(writer.g['bufferViews'])-1,'Unexpected texture view order')
        writer.raw=writer.raw[:view['byteOffset']]
        writer.g['bufferViews'].pop();image['bufferView']=writer.view((out/'AutoFace.png').read_bytes())
        mesh=writer.g['meshes'][0]
        mesh['extras']={'targetNames':NAMES};mesh['weights']=[0.]*len(NAMES)
        info={}
        for idx,g in enumerate(self.attrs):
            t=self.m.triangles(idx)
            if idx:t=np.vstack([self.face_t,*self.tri])
            writer.surface(idx,t,g)
            targets=[]
            zero=None
            for name,delta in self.delta[idx].items():
                require(np.isfinite(delta).all(),'Nonfinite '+name)
                mask=np.flatnonzero(np.any(delta!=0,axis=1))
                info.setdefault(name,[]).append(dict(primitive=idx,moved=len(mask),max_mm=float(np.linalg.norm(delta,axis=1).max()*1000)))
                if not len(mask):
                    if zero is None:zero=writer.accessor(delta,'VEC3',limits=True)
                    code=zero
                else:
                    ids=mask.astype('<u2' if len(delta)<65536 else '<u4')
                    code=len(writer.g['accessors'])
                    writer.g['accessors'].append(dict(componentType=5126,count=len(delta),type='VEC3',
                      min=delta.min(0).tolist(),max=delta.max(0).tolist(),
                      sparse=dict(count=len(ids),indices=dict(bufferView=writer.view(ids.tobytes()),componentType=5123 if ids.itemsize==2 else 5125),
                         values=dict(bufferView=writer.view(delta[ids].astype('<f4').tobytes())))))
                targets.append(dict(POSITION=code))
            mesh['primitives'][idx]['targets']=targets
        writer.save(out/'Aoi.glb')
        result=dict(schema='FaceLab.Shapes/1',glb_sha256=sha(out/'Aoi.glb'),source_sha256=self.m.hash,
          layer_source=sha(self.tex/'Face.png'),face_width_mm=self.scale*1000,appended=self.next-self.orig,
          keys=info,panels=self.panels,eye_profiles=self.stats,oral=self.oral,
          blend=dict(layout='separate_lids_and_speech',correctives=NAMES[18 if shallow else 20:],mid_formula='4*b*(1-b)'))
        (out/'shapes.json').write_text(json.dumps(result,indent=2,allow_nan=False),encoding='utf8')
        return result
if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for k in ['input','texture','out']:p.add_argument('--'+k,type=Path,required=True)
    p.add_argument('--shallow',action='store_true',help='Use the diagnostic shallow-mouth version for comparison')
    a=p.parse_args()
    if a.shallow:NAMES.remove('TongueUp');NAMES.remove('JawOpen')
    x=Builder(a.input,a.texture).build(a.out,a.shallow)
    print('Ready',len(x['keys']),'keys in',a.out,x['glb_sha256'])
