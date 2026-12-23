"""Depth, jaw profile and edge continuity for two or more rest-pose FaceLab meshes."""
from pathlib import Path
import argparse,hashlib,json,struct
import numpy as np
import moderngl as mg

def require(c,m):
    if not c:raise ValueError(m)

def mag(v):return np.linalg.norm(v,axis=-1)
def dot(a,b):return np.einsum('ij,ij->i',a,b)
def count(mask):return int(np.count_nonzero(mask))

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
        self.names=self.mesh.get('extras',{}).get('targetNames',[])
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


def unit(v):return v/np.maximum(mag(v)[...,None],1e-24)
def norm(p,t):
    a,b,c=p[t].transpose(1,0,2)
    return unit(np.cross(b-a,c-a))
def degrees(x):return np.rad2deg(np.arccos(np.clip(x,-1,1)))
def stats(v):
    if len(v)==0:return None
    return dict(zip(('min','p05','median','p95','p99','max'),map(float,np.quantile(v,[0,.05,.5,.95,.99,1]))))
def per(v):
    if len(v)==0:return None
    return dict(count=len(v),**stats(v),mean=float(np.mean(v)),abs_p95=float(np.quantile(np.abs(v),.95)))
def group(m):
    i=m.slots.index('AutoFace')
    return m.attr(i,'POSITION').astype('f8')*1000,m.read(m.parts[i]['indices']).reshape(-1,3).astype('i4')

class Mesh:
    def __init__(self,path,original=None):
        self.path=path
        m=self.m=Model(path)
        p,t=group(m)
        self.p=p;self.t=t
        self.n=norm(p,t)
        self.code=np.ones(len(t),'u1') # 1 original, 2 bridge, 3 collar, 4 lip, 0 other
        if original is not None:
            data=self.meta=json.loads(path.with_name('shapes.json').read_bytes())
            require(m.sha==data['glb_sha256'] and original.m.sha==data['source_sha256'],'Mismatched source or shape hash')
            panels={a['part']:a for a in data['panels']}
            self.vs={}
            for k,a in panels.items():
                lo=a['offset'];hi=lo+a['vertices'];self.vs[k]=np.arange(lo,hi)
            retained=len(original.t)-data['oral']['source_cut_count']
            self.code[retained:]=0
            base=min(q['offset'] for q in panels.values())
            # Bridge may contain retained-only triangles from a concave border.
            # FaceLab writes retained, eye panels, bridge then paired lip/cavity panels.
            b=retained
            for tag,q in panels.items():
                if tag in ('PerioralSkin','Bridge','PerioralBridge'):break
                b+=q['faces']
            e=b+data['oral']['bridge_triangles']
            require(0<retained<=b<e<len(t),'Unexpected triangle ranges')
            require((t[:retained]<base).all(),'Retained skin must precede appended panels')
            self.code[b:e]=2
            for k,tag in enumerate(['PerioralSkin','LipRim'],3):
                q=panels[tag];lo=q['offset'];hi=lo+q['vertices']
                sel=(t.min(1)>=lo)&(t.max(1)<hi)
                self.code[sel]=k
            self.code[b:e]=2
            for code,tag in ((3,'PerioralSkin'),(4,'LipRim')):
                require(count(self.code==code)==panels[tag]['faces'],f'Invalid {tag} face order')
            self.w=float(data['oral']['mouth_width_mm'])
            require(0.<self.w and np.isfinite(self.w),'Invalid mouth scale')
            rim=p[self.vs['LipRim']]
            # Use the measured mouth line instead of an absolute avatar coordinate.
            near=rim[np.argsort(abs(rim[:,0]-np.mean(rim[:,0])))[:4]]
            self.o=np.mean(near,axis=0)
            self.bounds=base,b,e
        else:self.meta=None

def edge_groups(mesh,origin,width,shift):
    p,t,code,n=mesh.p,mesh.t,mesh.code,mesh.n
    vic=np.all(np.abs((p[:,:2]-origin[:2])/width)<[1.05,.75],axis=1)
    reg=(code>0)&(code<4)&np.any(vic[t],axis=1)
    f=np.where(reg)[0]
    tr=t[f]
    # Identical positions across UV seams are a single geometric point.
    xyz,remap=np.unique(p,axis=0,return_inverse=True)
    v=remap.ravel()[tr]
    edge=np.sort(np.stack([v.ravel(),np.roll(v,-1,axis=1).ravel()],1),axis=1)
    _,cnt=np.unique(edge,axis=0,return_counts=True)
    ids=np.lexsort((edge[:,1],edge[:,0]))
    start=np.cumsum(cnt)-cnt
    first=start[cnt==2]
    a,b=f[ids[first]//3],f[ids[first+1]//3]
    ang=degrees(dot(n[a],n[b]))
    pairs=np.sort(np.c_[code[a],code[b]],axis=1)
    report={}
    for kind,select in [('original',[1,1]),('outer_join',[1,2]),('bridge',[2,2]),('inner_join',[2,3]),('collar',[3,3])]:
        use=(pairs==select).all(1)
        if not use.any():continue
        worst=np.where(use)[0][ang[use].argmax()]
        mid=p[t[[a[worst],b[worst]]]].mean((0,1))
        report[kind]=dict(**per(ang[use]),over30=count(ang[use]>30),over60=count(ang[use]>60),
            worst_mm_from_mouth=(mid-origin).tolist(),worst_faces=[int(a[worst]),int(b[worst])])
        if kind in ('inner_join','outer_join'):
            knots=xyz[edge[ids[first[use]]]][:,:,:2]
            mid=(knots.mean(1)-origin[:2])/width
            cross=unit(knots[:,0]-knots[:,1])[:,::-1]*[-1,1]
            # Residual from the source profile across equal offsets on each side.
            def depth_changes(points):
                x,y=np.floor((points+1.)*.5*len(shift)).astype(int).T
                good=(x>=0)&(y>=0)&(x<len(shift))&(y<len(shift))
                val=np.full(len(x),np.nan)
                val[good]=shift[y[good],x[good]]
                return val
            diff=depth_changes(mid+.018*cross)-depth_changes(mid-.018*cross)
            report[kind]['depth_step_excess_abs_mm']=per(abs(diff[np.isfinite(diff)]))
            report[kind]['edge_length_total_mm']=float(mag(knots[:,0]-knots[:,1]).sum())
    if (code==2).any():
        bridge=t[code==2];v=p[bridge];l=mag(v[:,:,:2]-np.roll(v[:,:,:2],1,axis=1))
        area=mag(np.cross(v[:,1]-v[:,0],v[:,2]-v[:,0]))/2
        report['bridge_geometry']=dict(exact_faces=len(bridge),inclination_deg=per(degrees(n[code==2,2])),
            longest_xy_mm=per(l.max(1)),area_mm2=per(area),
            steep60=count(n[code==2,2]<.5),steep60_mm2=float(area[n[code==2,2]<.5].sum()))
    return report

def depth(ctx,m,o,w,N):
    # XYZ in mm relative to neutral lip centre. Full frontal depth, one sample per pixel.
    fb=ctx.framebuffer(ctx.texture((N,N),4,dtype='f4'),ctx.depth_renderbuffer((N,N)))
    pr=ctx.program(vertex_shader="""#version 330
        in vec3 xyz;
        out float z;
        uniform float width;
        void main(){z=xyz.z;gl_Position=vec4(xyz.xy/width,-xyz.z/(4.*width),1.);}
        """,fragment_shader="""#version 330
        uniform float tag;in float z;
        out vec4 c;
        void main(){c=vec4(z,tag,0.,1.);}
        """)
    v=ctx.buffer((m.p-o).astype('f4'));pr['width'].value=w
    ctx.enable_only(mg.DEPTH_TEST|mg.CULL_FACE)
    fb.use();fb.clear(0.,0.,0.,0.)
    for code in (1,2,3,4):
        t=m.t[m.code==code]
        if not len(t):continue
        b=ctx.buffer(t.astype('u4'));vao=ctx.vertex_array(pr,[(v,'3f','xyz')],b)
        pr['tag'].value=code
        vao.render()
        vao.release();b.release()
    out=np.frombuffer(fb.read(components=4,dtype='f4'),'f4').reshape(N,N,4)
    z,code=out[:,:,0].copy(),out[:,:,1].astype('u1')
    z[code==0]=np.nan
    v.release();fb.release();pr.release()
    return z,code

def measure(ctx,m,o,w,N,reference):
    z,c=depth(ctx,m,o,w,N)
    dz=z-reference
    finite=np.isfinite(dz)
    result=dict(sha256=m.m.sha,edges_deg=edge_groups(m,o,w,dz))
    require(result['edges_deg'].get('outer_join',{}).get('count')==m.meta['oral']['source_border_count'],
            'Bridge does not share the full source border')
    require(result['edges_deg'].get('inner_join',{}).get('count')==m.meta['oral']['rim_vertices'],
            'Bridge does not share the full perioral support loop')
    result['surface_shift_mm']={}
    for name,sel in [('bridge',c==2),('collar',c==3),('lip',c==4),('all_skin',(c==2)|(c==3))]:
        ok=sel&finite
        if not ok.any():continue
        data=dz[ok]
        row,col=np.unravel_index(np.argmin(np.where(ok,dz,np.inf)),dz.shape)
        result['surface_shift_mm'][name]=dict(**per(data),most_inset_xy_mm=(((np.array([col,row])+.5)*2/N-1)*w).tolist(),
            inset_area_mm2=float(count(data<-.025*w)*(2*w/N)**2))
    # Envelope equals side view's frontmost point for each horizontal slice.
    x=((np.arange(N)+.5)*2/N-1)*w
    colsel=np.abs(x)<.85*w
    row=np.abs(x)<.60*w
    handle=np.where(row)[0]
    def front(v):
        return np.max(np.where(np.isfinite(v[np.ix_(row,colsel)]),v[np.ix_(row,colsel)],-np.inf),axis=1)
    a,b=front(reference),front(z)
    keep=np.isfinite(a)&np.isfinite(b)
    y=x[handle][keep];a=a[keep];b=b[keep]
    delta=b-a
    result['side_shift_mm']=dict(**per(delta),most_inset_y_mm=float(y[delta.argmin()]),most_outset_y_mm=float(y[delta.argmax()]))
    for nm,v in [('original',a),('generated',b)]:
        # Bend angle over a fixed support on both sides, normalized to mouth width.
        off=max(1,round(.03*N/2))
        slope=np.arctan2(v[off:]-v[:-off],y[off:]-y[:-off])
        bend=np.abs(np.rad2deg(slope[off:]-slope[:-off]))
        result[nm+'_profile_bend_deg']=dict(**per(bend),peak_y_mm=float(y[off:-off][bend.argmax()]))
        yy=y[off:-off]
        outer=np.abs(yy)>.12*w
        tail=bend[outer]
        result[nm+'_outside_lip_bend_deg']=dict(**per(tail),peak_y_mm=float(yy[outer][tail.argmax()]))
    return result,np.c_[y,a,b,delta]

def analysis(path,targets,out,N):
    require(N>=384,'Expected a depth grid of at least 384 pixels')
    ctx=mg.create_standalone_context(require=330)
    src=Mesh(path)
    models=[Mesh(t,src) for t in targets]
    o,w=models[0].o,models[0].w
    out.mkdir(parents=True,exist_ok=True)
    z,_=depth(ctx,src,o,w,N)
    result=dict(source_sha256=src.m.sha,lip_center_mm=o.tolist(),width_mm=w,size=N,
                pixel_mm=2*w/N,records=[])
    for idx,m in enumerate(models):
        record,profile=measure(ctx,m,o,w,N,z)
        result['records'].append(record)
        np.savetxt(out/f'profile_{idx+1}.csv',profile,delimiter=',',header='y_mm,source_z_mm,target_z_mm,delta_z_mm',comments='',fmt='%.7f')
        print(m.path,'envelope',record['side_shift_mm'])
        for k,v in record['edges_deg'].items():
            if 'p95' in v: print(k,v['count'],round(v['p95'],2),round(v['max'],2),v['over60'])
        for k,v in record['surface_shift_mm'].items():
            print(k,round(v['min'],3),round(v['median'],3),round(v['max'],3),round(v['abs_p95'],3))
    (out/'profile.json').write_text(json.dumps(result,indent=2,allow_nan=False),encoding='utf8')
    ctx.release()
    return result

if __name__=='__main__':
    a=argparse.ArgumentParser(description='Compare actual mouth geometry with neutral FaceLab GLB.')
    a.add_argument('--neutral',type=Path,required=True)
    a.add_argument('--after',type=Path,nargs='+',required=True)
    a.add_argument('--out',type=Path,required=True)
    a.add_argument('--size',type=int,default=1536)
    args=a.parse_args()
    analysis(args.neutral,args.after,args.out,args.size)

