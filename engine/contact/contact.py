"""Measure tongue support, cavity gaps and tooth contact on FaceLab.Shapes GLBs."""
from pathlib import Path
import argparse,hashlib,json,struct
import numpy as np

def require(c,m):
    if not c:raise ValueError(m)

def mag(v):return np.linalg.norm(v,axis=-1)
def dot(a,b):return np.einsum('ij,ij->i',a,b)
def count(mask):return int(np.count_nonzero(mask))
def key(v):return np.ascontiguousarray(v,dtype='<f4').view(np.dtype((np.void, 12))).ravel()

class Model:
    def __init__(self,path):
        data=path.read_bytes()
        magic,version,size,n,kind=struct.unpack_from('<4sIII4s',data)
        require(magic==b'glTF' and version==2 and size==len(data) and kind==b'JSON','Invalid GLB')
        self.sha=hashlib.sha256(data).hexdigest()
        self.g=json.loads(data[20:20+n])
        self.raw=memoryview(data)[28+n:]
        self.mesh,=self.g['meshes']
        self.parts=self.mesh['primitives']
        self.names=self.mesh['extras']['targetNames']
        self.slots=[self.g['materials'][p['material']]['name'] for p in self.parts]
    def block(self,a,n,dtype,width):
        v=self.g['bufferViews'][a['bufferView']]
        dt=np.dtype({5121:'u1',5123:'<u2',5125:'<u4',5126:'<f4'}[dtype])
        off=v.get('byteOffset',0)+a.get('byteOffset',0)
        return np.ndarray((n,width),dt,buffer=self.raw,offset=off,strides=(v.get('byteStride',width*dt.itemsize),dt.itemsize))
    def read(self,i):
        a=self.g['accessors'][i]
        n=a['count']
        w={'SCALAR':1,'VEC2':2,'VEC3':3,'VEC4':4}[a['type']]
        t=a['componentType']
        v=self.block(a,n,t,w) if 'bufferView' in a else np.zeros((n,w),'f4')
        if 'sparse' in a:
            s=a['sparse']
            ix=s['indices']
            ids=self.block(ix,s['count'],ix['componentType'],1).ravel()
            require(np.all(ids[1:]>ids[:-1]) and ids[-1]<n,'Invalid sparse indices')
            v=v.copy()
            v[ids]=self.block(s['values'],s['count'],t,w)
        if a.get('normalized'):v=v.astype(float)/np.iinfo(v.dtype).max
        return v
    def attr(self,i,name):return self.read(self.parts[i]['attributes'][name])



# Lip contact diagnostics for FaceLab.Shapes GLBs. All geometric distances in mm.
import csv,cv2,moderngl as mg
from scipy.spatial import cKDTree
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components

def hit(A,B,points=None):
    # Strict transverse interior intersections only. Shared edges are not crossings.
    a,b,c=B.transpose(1,0,2);e1=b-a;e2=c-a;out=np.zeros(len(A),bool)
    for i in range(3):
        s=A[:,i];d=A[:,(i+1)%3]-s;q=s-a;h=np.cross(d,e2);det=dot(e1,h)
        good=np.abs(det)>1e-10*np.maximum(mag(d)*mag(e1)*mag(e2),1e-30)
        det[~good]=1.
        k=np.cross(q,e1)
        u=dot(q,h)/det;v=dot(d,k)/det;t=dot(e2,k)/det
        ep=1e-7
        pick=good&(u>ep)&(v>ep)&(u+v<1-ep)&(t>ep)&(t<1-ep)
        if points is not None and pick.any():points.append(s[pick]+t[pick,None]*d[pick])
        out|=pick
    return out

def min_sq(A,B):
    # Exhaustive nearest-point types for disjoint triangles in each candidate pair:
    # vertex/interior, vertex/edge (including endpoints), edge/edge.
    d2=np.full(len(A),np.inf)
    for U,V in ((A,B),(B,A)):
        a,b,c=V.transpose(1,0,2)
        n=np.cross(b-a,c-a)
        den=np.maximum(dot(n,n),1e-40)
        for i in range(3):
            p=U[:,i];inside=np.ones(len(U),bool)
            for j in range(3):
                q=V[:,j];e=V[:,(j+1)%3]-q
                inside&=dot(n,np.cross(e,p-q))>=0
                t=np.clip(dot(e,p-q)/np.maximum(dot(e,e),1e-40),0.,1.)
                diff=p-q-t[:,None]*e
                d2=np.minimum(d2,dot(diff,diff))
            d2=np.minimum(d2,np.where(inside&(den>1e-35),dot(p-a,n)**2/den,np.inf))
    for i in range(3):
        for j in range(3):
            a=A[:,i];b=B[:,j];u=A[:,(i+1)%3]-a;v=B[:,(j+1)%3]-b
            n=np.cross(u,v)
            den=np.maximum(dot(n,n),1e-40)
            s=dot(n,np.cross(b-a,v))/den;t=dot(n,np.cross(b-a,u))/den
            good=(s>=0)&(s<=1)&(t>=0)&(t<=1)&(den>1e-35)
            d2=np.minimum(d2,np.where(good,dot(a-b,n)**2/den,np.inf))
    return d2

def surface(A,B,points=None):
    # KD-tree seeds an upper bound, then reject AABBs too far apart even for that bound.
    a=A.reshape(-1,3);b=B.reshape(-1,3)
    upper=float(cKDTree(b).query(a)[0].min())
    lo,hi=A.min(1),A.max(1);blo,bhi=B.min(1),B.max(1)
    pairs=0;best=upper
    for start in range(0,len(A),256):
        sel=slice(start,start+256)
        i,j=np.where((lo[sel,0,None]<=bhi[:,0]+best)&(hi[sel,0,None]>=blo[:,0]-best))
        i+=start
        for axis in [1,2]:
            ok=(lo[i,axis]<=bhi[j,axis]+best)&(hi[i,axis]>=blo[j,axis]-best)
            i,j=i[ok],j[ok]
        if not len(i):continue
        v=np.maximum(0.,np.maximum(lo[i]-bhi[j],blo[j]-hi[i]))
        sq=dot(v,v)
        ok=sq<=1e-28
        if ok.any():
            aa=A[i[ok]];bb=B[j[ok]]
            pairs+=count(hit(aa,bb,points)|hit(bb,aa,points))
            if pairs:best=0.
        if best>1e-10:
            # Refine early to prune the more expensive cases.
            ids=np.argsort(sq)
            for block in range(0,len(ids),2048):
                ix=ids[block:block+2048]
                ix=ix[sq[ix]<best*best]
                if not len(ix):break
                best=min(best,float(np.sqrt(min_sq(A[i[ix]],B[j[ix]]).min())))
    return dict(min_mm=round(best,7),crossing_pairs=pairs,vertex_upper_mm=round(upper,7))

def connectivity(t,labels,n):
    # Count distinct index components, including cross-panel bridges. Count exact
    # duplicate positions separately so UV splits are not mistaken for welded topology.
    a=t.ravel();b=np.roll(t,1,axis=1).ravel()
    graph=coo_matrix((np.ones(len(a),'u1'),(a,b)),shape=(n,n))
    _,group=connected_components(graph,directed=False)
    tg=labels==1;oralg=labels==2
    tc=np.unique(group[tg]);wc=np.unique(group[oralg])
    return dict(tongue_components=len(tc),wall_components=len(wc),
                shared_components=len(np.intersect1d(tc,wc)),
                bridge_triangles=count(np.any(tg[t],1)&np.any(oralg[t],1)))

class Scan:
    tags=['other','Tongue','OralCavity','LipRim','PerioralSkin','Teeth']
    def __init__(self,path):
        m=self.m=Model(path)
        data=json.loads(path.with_name('shapes.json').read_bytes())
        require(data['glb_sha256']==m.sha,'shapes.json hash mismatch')
        panels={q['part']:q for q in data['panels']}
        self.face=m.slots.index('AutoFace')
        self.joy_loss=.60 if 'JoyMouth' in m.names else .80
        self.p=[m.attr(i,'POSITION').astype('f8')*1000 for i in range(len(m.parts))]
        self.targets={}
        for name in ('Viseme_A','Viseme_I','Viseme_O','Joy','JawOpen','TongueUp'):
            for i,q in enumerate(m.parts):
                target=q['targets'][m.names.index(name)]
                if 'POSITION' in target:
                    d=m.read(target['POSITION'])
                    if np.any(d):self.targets[name,i]=d.astype('f8')*1000
        p=self.p[self.face]
        tags=np.zeros(len(p),'u1')
        for k,tag in enumerate(self.tags[1:],1):
            a=panels[tag];lo=a['offset'];hi=lo+a['vertices']
            require(0<=lo<hi<=len(tags) and not tags[lo:hi].any(),f'Unexpected {tag} panel')
            tags[lo:hi]=k
        self.tris=[m.read(q['indices']).reshape(-1,3) for q in m.parts]
        t=self.tris[self.face]
        self.tags_v=tags
        self.tags_t=np.zeros(len(t),'u1')
        for tag in range(1,len(self.tags)):
            self.tags_t[np.all(tags[t]==tag,1)]=tag
        # Mixed triangles that explicitly connect tongue and wall are part of the root.
        mixed=(self.tags_t==0)&np.any(tags[t]==1,1)&np.any(tags[t]==2,1)
        self.tags_t[mixed]=1
        self.tr={name:t[self.tags_t==k] for k,name in enumerate(self.tags) if k}
        self.topology=connectivity(t,tags,len(p))
        self.topology['triangles']={k:len(v) for k,v in self.tr.items()}
        lip=p[tags==3]
        self.center=(lip.max(0)+lip.min(0))*.5
        self.width=float(np.ptp(lip[:,0]))
        self.span=1.65*self.width
        require(self.span>0,'Invalid lip reference size')
    def morph(self,keys):
        q=[p.copy() for p in self.p]
        for name,w in keys.items():
            for i,v in enumerate(q):
                if (name,i) in self.targets:v+=w*self.targets[name,i]
        return q
    def geometry(self,q):
        p=q[self.face]
        tg=p[self.tr['Tongue']]
        bowl=p[self.tr['OralCavity']]
        teeth=p[self.tr['Teeth']]
        # Lower half classified by deformed lip midline, using triangle centroids.
        lip_y=p[self.tags_v==3,1]
        lower=(bowl[:,:,1].mean(1)<(lip_y.min()+lip_y.max())/2)
        low=surface(tg,bowl[lower]);upper=surface(tg,bowl[~lower])
        roots=np.intersect1d(key(p[self.tags_v==1]),key(p[self.tags_v==2]))
        sample=[]
        tooth=surface(tg,teeth,sample)
        self.cross_samples=np.vstack(sample) if sample else np.empty((0,3))
        return dict(lower_wall=low,upper_wall=upper,teeth=tooth,
                    coincident_tongue_wall_vertices=len(roots),
                    free_of_wall=bool(self.topology['shared_components']==0 and
                        min(low['min_mm'],upper['min_mm'])>self.width*1e-5))


def f(x):return round(float(x),5)
def frac(mask):return f(np.mean(mask)) if len(mask) else None
def quant(values,q=.5):return f(np.quantile(values,q)) if len(values) else None

def measure(image,depth,pitch):
    # Resolve the lowest visible tongue sample in each projected column.
    lab=image[:,:,3];h,w=lab.shape
    tongue=lab==1
    x=np.where(tongue.sum(0)>=2)[0]
    last=h-1-tongue[::-1,x].argmax(0)
    y=np.arange(h)[:,None]
    below=y>last
    stop=np.argmax(below&(lab[:,x]!=2),axis=0)
    ok=(stop>last)&np.isin(lab[stop,x],[3,4,5])
    x,last,stop=x[ok],last[ok],stop[ok]
    size=stop-last-1
    valid=size>=2
    dist=size*pitch
    wall=np.zeros_like(tongue)
    wall[:,x]=(y>last)&(y<stop)
    # Compare unlit sRGB luma, sampled along the column. Gaps must be in the
    # cavity material and darker than the visible underside of the tongue.
    def luma(bgr):return bgr[...,2]*.2126+bgr[...,1]*.7152+bgr[...,0]*.0722
    ref=luma(image[last,x,:3])
    yi,xi=np.where(wall[:,x])
    dark_px=luma(image[yi,x[xi],:3])<.70*ref[xi]
    dark=np.bincount(xi[dark_px],minlength=len(x))
    # At least two visible cavity samples and at least half of them dark.
    dark_col=valid&(dark>=2)&(2*dark>=size)
    center=np.zeros(len(x),bool)
    if len(x):center=np.abs(x-(x.max()+x.min())/2)<=(x.max()-x.min())*.25
    # Positive means the near edge of this dark band is behind the tongue.
    jump=depth[last+1,x]-depth[last,x]
    contiguous=np.zeros(w,bool);contiguous[x[dark_col]]=True
    b=np.where(np.diff(np.r_[False,contiguous,False]))[0]
    longest=(b[1::2]-b[::2]).max(initial=0)
    stats=dict(tongue_mm2=f(count(tongue)*pitch**2),cavity_mm2=f(count(lab==2)*pitch**2),
        tongue_cols=count(tongue.any(0)),valid_cols=len(x),central_cols=count(center),
        gap_cols_frac=frac(valid),dark_gap_cols_frac=frac(dark_col),
        central_dark_frac=frac(dark_col[center]),midline_gap_mm=quant(dist[center]),
        gap_med_mm=quant(dist),gap_p95_mm=quant(dist,.95),gap_max_mm=quant(dist,1.),
        gap_mm2=f(count(wall)*pitch**2),dark_gap_mm2=f(count(dark_px)*pitch**2),
        longest_dark_run_mm=f(longest*pitch),
        depth_step_med_mm=quant(jump[dark_col]),depth_step_p95_mm=quant(jump[dark_col],.95),
        central_dark_suspicion=bool(frac(dark_col[center])>=.5) if count(center)>=5 else None)
    return stats,wall

def check_cross(view,depth,angle,s):
    """Test strict tooth-tongue intersection points against visible depth."""
    n=len(depth);pitch=s.span/n
    x,y,z=(s.cross_samples-s.center).T
    c=np.cos(np.radians(angle));b=np.sin(np.radians(angle))
    u=np.floor(n*.5+(x*c-z*b)/pitch).astype(int)
    v=np.floor(n*.5-y/pitch).astype(int)
    d=-(x*b+z*c)
    ok=(u>0)&(u<n-1)&(v>0)&(v<n-1)
    u=u[ok];v=v[ok];d=d[ok]
    delta=depth[v,u]-d
    tooth=np.zeros(len(u),bool);tongue=tooth.copy()
    for i in (-1,0,1):
        for j in (-1,0,1):
            label=view[v+i,u+j,3]
            near=np.abs(depth[v+i,u+j]-d)<=2*pitch
            tooth|=(label==5)&near
            tongue|=(label==1)&near
    both=tooth&tongue
    return dict(tooth_cross_samples=len(u),tooth_near_surface=count(abs(delta)<=2*pitch),
        tooth_tongue_edge_samples=count(both),
        tooth_cross_occlusion_mm=quant(-delta,.05),tooth_min_occlusion_mm=quant(-delta,0.))

class Render:
    def __init__(self,s,size):
        self.size=size;self.scan=s
        ctx=self.ctx=mg.create_standalone_context(require=330)
        self.depth=ctx.depth_texture((size,size))
        self.fb=ctx.framebuffer(ctx.texture((size,size),4),self.depth)
        self.half_depth=s.span*6
        pr=self.program=ctx.program(vertex_shader="""#version 330
        in vec3 xyz;
        in vec2 coord;
        out vec2 uv;
        uniform vec3 center;
        uniform float scale,yaw,half_depth;
        void main(){
            vec3 p=xyz-center;
            p.xz=mat2(cos(yaw),sin(yaw),-sin(yaw),cos(yaw))*p.xz;
            gl_Position=vec4(p.xy*scale,-p.z/half_depth,1.);
            uv=coord;
        }""",fragment_shader="""#version 330
        in vec2 uv;
        uniform sampler2D tex;
        uniform float id;
        out vec4 color;
        void main(){color=vec4(texture(tex,uv).rgb,id/255.);}
        """)
        pr['center'].value=tuple(s.center)
        pr['scale'].value=2./s.span;pr['half_depth'].value=self.half_depth
        self.draws=[];self.buffers=[]
        m=s.m
        for i,p in enumerate(m.parts):
            mat=m.g['materials'][p['material']]
            base=mat['pbrMetallicRoughness']['baseColorTexture']
            source=m.g['textures'][base['index']]['source']
            v=m.g['bufferViews'][m.g['images'][source]['bufferView']]
            b=v.get('byteOffset',0)
            im=cv2.imdecode(np.frombuffer(m.raw[b:b+v['byteLength']],dtype='u1'),cv2.IMREAD_COLOR)
            tex=ctx.texture(im.shape[1::-1],3,im)
            tex.filter=mg.LINEAR,mg.LINEAR
            buf=ctx.buffer(reserve=len(s.p[i])*12)
            self.buffers.append(buf)
            attr=ctx.buffer(m.attr(i,'TEXCOORD_'+str(base.get('texCoord',0))).astype('f4'))
            t=s.tris[i]
            labels=s.tags_t if i==s.face else np.zeros(len(t),'u1')
            for k in np.unique(labels):
                indices=ctx.buffer(t[labels==k].astype('u4'))
                vao=ctx.vertex_array(pr,[(buf,'3f','xyz'),(attr,'2f','coord')],indices)
                self.draws.append((tex,vao,int(k),mat.get('doubleSided',False)))
    def update(self,q):
        for buf,v in zip(self.buffers,q):buf.write(v.astype('f4'))
    def draw(self,angle,save):
        self.fb.use();self.fb.clear(.94,.92,.92,0.)
        self.program['yaw'].value=np.radians(angle)
        for tex,vao,k,both in self.draws:
            self.ctx.enable_only(mg.DEPTH_TEST|(0 if both else mg.CULL_FACE))
            self.program['id'].value=float(k)
            tex.use();vao.render()
        n=self.size
        image=np.frombuffer(self.fb.read(components=4),'u1').reshape(n,n,4)[::-1]
        dz=np.frombuffer(self.depth.read(),'f4').reshape(n,n)[::-1]
        depth=(dz-.5)*2*self.half_depth
        stats,gap=measure(image,depth,self.scan.span/n)
        stats.update(check_cross(image,depth,angle,self.scan))
        if save:
            # Unlit BGR and false-colour ID pass. Bright yellow marks cavity band.
            col=np.array([[99,99,99],[143,90,245],[40,23,65],[95,30,104],[179,181,216],[242,242,255]],'u1')
            mask=col[image[:,:,3]]
            mask[gap]=[0,222,250]
            rgb=np.hstack([image[:,:,:3],mask])
            save.write_bytes(cv2.imencode('.png',rgb)[1].tobytes())
        return stats

def states(steps,joy_loss):
    for i in range(steps+1):
        t=i/steps
        yield 'JawTongue',t,dict(JawOpen=t,TongueUp=t)
        yield 'JawFullTongue',t,dict(JawOpen=1.,TongueUp=t)
        yield 'Jaw',t,dict(JawOpen=t)
        for k in 'AIO':
            yield k,t,{'Viseme_'+k:t}
            # UE example with Joy active, no blinking and progressively louder speech.
            yield 'Joy'+k,t,{'Viseme_'+k:t,'Joy':round(1-joy_loss*t,9)}

def main():
    ap=argparse.ArgumentParser(description='Evaluate tongue support and visible cavity separation in GLB morph sweeps.')
    ap.add_argument('--input',required=True,type=Path)
    ap.add_argument('--out',required=True,type=Path)
    ap.add_argument('--steps',type=int,default=10)
    ap.add_argument('--size',type=int,default=768)
    ap.add_argument('--no-images',action='store_true')
    a=ap.parse_args()
    require(a.steps>=1 and a.size>=256,'Expected --steps >= 1 and --size >= 256')
    a.out.mkdir(parents=True,exist_ok=True)
    s=Scan(a.input)
    render=Render(s,a.size)
    angles=[0,-40,40]
    report=dict(schema='FaceLab.Contact/1',glb_sha256=s.m.sha,
        shapes_sha256=hashlib.sha256(a.input.with_name('shapes.json').read_bytes()).hexdigest(),
        resolution=a.size,steps=a.steps,angles_deg=angles,pixel_mm=s.span/a.size,joy_loss=s.joy_loss,
        lip_width_mm=s.width,center_mm=s.center.tolist(),topology=s.topology,states=[])
    cache={};rows=[]
    for label,t,keys in states(a.steps,s.joy_loss):
        keys={k:w for k,w in keys.items() if w}
        code=tuple(sorted(keys.items()))
        if code not in cache:
            q=s.morph(keys)
            render.update(q)
            geo=s.geometry(q)
            views={}
            for yaw in angles:
                save=None
                if not a.no_images and (t==1 or label=='JawTongue' and t in (0,.5) or label=='JawFullTongue' and t in (0,.5)):
                    save=a.out/f'{label}_{t:.2f}_{yaw}.png'
                views[str(yaw)]=render.draw(yaw,save)
            cache[code]=geo,views
        geo,views=cache[code]
        report['states'].append(dict(label=label,t=t,weights=keys,geometry=geo,views=views))
        for yaw,v in views.items():
            rows.append(dict(label=label,t=t,yaw=yaw,free_of_wall=geo['free_of_wall'],
                floor_clearance_mm=geo['lower_wall']['min_mm'],floor_crossings=geo['lower_wall']['crossing_pairs'],
                teeth_clearance_mm=geo['teeth']['min_mm'],teeth_crossings=geo['teeth']['crossing_pairs'],**v))
        if label=='JawTongue' or t==1.:
            print(label,t,'floor',geo['lower_wall']['min_mm'],'dark fraction',*[v['dark_gap_cols_frac'] for v in views.values()],
                'center median mm',*[v['midline_gap_mm'] for v in views.values()],flush=True)
    report['distinct_poses']=len(cache)
    require(any(r['tongue_mm2']>0 for r in rows),'No tongue pixels seen at any sampled pose')
    (a.out/'contact.json').write_text(json.dumps(report,indent=2,allow_nan=False),encoding='utf8')
    with (a.out/'contact.csv').open('w',encoding='utf-8-sig',newline='') as stream:
        wr=csv.DictWriter(stream,fieldnames=rows[0].keys());wr.writeheader();wr.writerows(rows)

if __name__=='__main__':main()


