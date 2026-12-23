"""Optional local jaw-tip rounder. One upright, indexed GLB, +Y up +Z forward, rest pose.
Uses FaceLab's AutoFace, or a companion partition directory for a raw GLB.
Analytic vertical displacement, with inverse-transpose transport of local normals.
"""
from pathlib import Path
import sys,struct,hashlib,json,argparse
import numpy as np
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components
from scipy.ndimage import gaussian_filter1d
from rig.build import Model

def require(condition,message):
    if not condition: raise ValueError(message)
def digest(b):return hashlib.sha256(b).hexdigest()
def key(p):return np.ascontiguousarray(p).view(np.dtype((np.void,12))).ravel()
def node_check(m):
    require(len(m.g['meshes'])==1 and len([n for n in m.g['nodes'] if 'mesh' in n])==1,'Expected a single upright character in mesh-local coordinates')
    require(not m.g.get('extensionsRequired') or not any(k in str(m.g['extensionsRequired']) for k in ['meshopt','draco','quantization']),'Compressed geometry unsupported')
    streams={}
    for i,part in enumerate(m.prims):
        require(part.get('mode',4)==4 and 'indices' in part and not part.get('targets'),'Indexed triangles without morph targets required')
        d=part['attributes']
        require('TANGENT' not in d,'Explicit tangents require a tangent rebuild')
        ids=d['POSITION'],d['NORMAL']
        for j in ids:
            a=m.g['accessors'][j]
            require(a['type']=='VEC3' and a['componentType']==5126 and 'sparse' not in a and 'bufferView' in a,'Packed float32 POSITION and NORMAL required')
            k=a['bufferView'];v=m.g['bufferViews'][k]
            require(not v.get('byteStride') and v.get('buffer',0)==0 and not a.get('byteOffset') and v['byteLength']==a['count']*12,'Dedicated packed streams required')
            require(sum(q.get('bufferView')==k for q in m.g['accessors'])==1,'Aliased vertex stream')
            begin=v.get('byteOffset',0)
            for other,u in enumerate(m.g['bufferViews']):
                lo=u.get('byteOffset',0)
                require(other==k or lo>=begin+v['byteLength'] or lo+u['byteLength']<=begin,'Overlapping buffer views')
        require(ids[0]!=ids[1] and all(not set(ids).intersection(s) or ids==s for s in streams),'Conflicting stream reuse')
        streams.setdefault(ids,[]).append(i)
    return streams

def locate(m,part):
    members=[j for j,p in enumerate(m.prims) if m.g.get('materials') and 'material' in p and m.g['materials'][p['material']].get('name')=='AutoFace']
    if len(members)==1:
        j=members[0];f=m.vertices(j,'POSITION')[np.unique(m.triangles(j))].astype(float)
        lo,hi=np.quantile(f,[.001,.999],axis=0)
        width=hi[0]-lo[0];cx=.5*(lo[0]+hi[0])
        require(.48*width<hi[1]-lo[1]<1.45*width and width>0,'Implausible face material bounds')
        b=f[(abs(f[:,0]-cx)<.084*width)&(f[:,2]>hi[2]-.294*width)]
        require(len(b)>60,'Insufficient lower-face coverage')
        guess=b[b[:,1].argmin()].copy()
        require(abs(guess[0]-cx)<.045*width and abs(guess[1]-lo[1])<.072*width,'Ambiguous chin tip')
        mode='AutoFace'
    else:
        require(part and len(m.prims)==1,'Expected AutoFace, or --partition with one raw primitive')
        meta=json.loads((part/'features.json').read_bytes())
        xy=np.array(meta['world_xy']);depth=np.array(meta['depth'])
        require(xy.shape==(28,2) and min(meta['peak'][j] for j in [0,2,4,24,26])>.4,'Insufficient landmark confidence')
        width=xy[4,0]-xy[0,0];cx=xy[2,0];y=xy[2,1];mz=np.median(depth[24:])
        require(width>0 and .10*width<np.median(xy[24:,1])-y<.35*width and abs(cx-xy[24:,0].mean())<.06*width,'Implausible landmark data')
        p=m.vertices(0,'POSITION')
        b=p[(abs(p[:,0]-cx)<.065*width)&(abs(p[:,1]-y)<.054*width)&(abs(p[:,2]-mz)<.18*width)]
        require(len(b)>25,'No chin surface near predicted location')
        guess=b[b[:,1].argmin()].astype(float);mode='partition'
        require(abs(guess[0]-cx)<.04*width and abs(guess[1]-y)<.034*width,'Check partition alignment with GLB')
    return width,guess,mode

def local_component(m,streams,w,tip):
    # Exact position IDs bridge UV and material splits. Restrict to connected chin skin.
    pts=[];tris=[];groups=[];count=0
    for ids,ii in streams.items():
        p=m.attr(ids[0]);q=(p-tip)/w
        inside=(abs(q[:,0])<.245)&(q[:,1]>-.051)&(q[:,1]<.180)&(q[:,2]>-.255)&(q[:,2]<.135)
        v=np.flatnonzero(inside);r=np.full(len(p),-1,dtype='i8');r[v]=count+np.arange(len(v))
        for j in ii:
            t=m.triangles(j)
            tris.append(r[t[inside[t].all(axis=1)]])
        groups.append((ids,v,count));count+=len(v);pts.append(p[v])
    t=np.vstack(tris);p=np.vstack(pts)
    require(len(t)>100,'Too few chin triangles')
    keys,first,rev=np.unique(key(p),return_index=True,return_inverse=True)
    rev=rev.ravel();pt=p[first].astype(float);t=rev[t]
    a=t.ravel();b=np.roll(t,1,axis=1).ravel()
    graph=coo_matrix((np.ones(len(a),dtype='u1'),(a,b)),shape=(len(pt),)*2)
    _,label=connected_components(graph,directed=False)
    good=label==label[np.argmin(np.linalg.norm(pt-tip,axis=1))]
    t=t[good[t[:,0]]]
    require(len(t)>100,'Isolated or sparse jaw')
    groups=[(ids,v[good[rev[k:k+len(v)]]]) for ids,v,k in groups]
    return groups,pt,t

def trace(p,t,w,seed):
    # Lower envelope of triangle intersections in the front depth band, not the neck.
    q=(p-seed)/w
    tri=q[t];mask=(tri[:,:,1].min(1)<.115)&(tri[:,:,2].max(1)>-.11)
    t=t[mask]
    e=np.concatenate([t[:,[0,1]],t[:,[1,2]],t[:,[2,0]]])
    e=np.unique(np.sort(e,axis=1),axis=0)
    u,v=q[e[:,0]],q[e[:,1]]
    u,v=np.minimum(u[:,0],v[:,0]),np.maximum(u[:,0],v[:,0])
    base=q[e[:,0]];delta=q[e[:,1]]-base
    xs=np.linspace(-.175,.175,281);ys=[];zs=[]
    for x in xs:
        ok=(u<=x)&(v>=x)&(abs(delta[:,0])>1.e-9)
        sec=base[ok]+((x-base[ok,0])/delta[ok,0])[:,None]*delta[ok]
        sec=sec[(sec[:,2]>-.11)&(sec[:,2]<.095)&(sec[:,1]>-.025)]
        require(len(sec)>0,'Incomplete lower-face section')
        a=sec[sec[:,1].argmin()]
        ys.append(a[1]);zs.append(a[2])
    ys=np.array(ys);zs=np.array(zs)
    smooth=gaussian_filter1d(ys,1.55)
    mid=np.argmin(smooth)
    require(abs(xs[mid])<.022,'Off-centre jaw')
    rr=np.array([.05,.1,.15])
    sides=np.array([np.interp(xs[mid]+sign*rr,xs,smooth)-smooth[mid] for sign in (-1,1)])
    require(np.all(sides>-.002) and np.max(np.abs(np.diff(sides,axis=0)))<.051 and np.all(sides[:,-1]<.16),'Occlusion or asymmetric jaw')
    tip=seed+w*np.array([xs[mid],ys[mid],zs[mid]])
    return tip,dict(radii_over_width=rr.tolist(),rise_over_width=sides.mean(0).tolist(),
        angle_deg=(180.-np.sum(np.degrees(np.arctan(sides/rr)),axis=0)).tolist(),left_right_rise=sides.tolist())

def ease(x):
    t=np.clip(x,0.,1.)
    return t*t*t*(10.-15.*t+6.*t*t)
def radial(x):
    return (.69*np.exp(-.5*(x/.033)**2)+.31*np.exp(-.5*(x/.080)**2))*ease((.205-np.abs(x))/.060)
def displacement(q):
    x,y,z=q.T
    return radial(x)*ease((.145-y)/.12)*ease((y+.044)/.041)*ease((z+.215)/.155)*ease((.119-z)/.078)
def amount(profile):
    # Conservative least-squares fit to three target opening angles. Units are face width.
    x=np.asarray(profile['radii_over_width'])
    target=np.tan(np.radians((180.-np.array([149.,143.,139.]))*.5))*x
    need=np.asarray(profile['rise_over_width'])-target
    k=1-radial(x)
    weight=np.array([2.5,1.,.5])
    a=np.sum(k*need*weight)/np.sum(k*k*weight)
    # Limit the change where the existing contour is already close to flat.
    upper=np.min((np.asarray(profile['rise_over_width'])-.195*x)/k)
    # Counter the projection bias of the sloped underside, retaining the flatness guard.
    a=float(np.clip(min(1.21*a,upper),0.,.021))
    return 0. if a<.002 or profile['angle_deg'][0]>=148.5 else a

def warp(p,n,w,tip,amp):
    q=(p.astype(float)-tip)/w
    val=displacement(q)
    new=p.copy()
    new[:,1]+=val*w*amp
    if n is None:return new,None
    normal=n.copy()
    active=(new[:,1]!=p[:,1])
    step=1.e-5
    grad=amp*np.stack([(displacement(q[active]+d)-displacement(q[active]-d))/(2*step) for d in np.eye(3)*step],axis=1)
    require(np.all(1.+grad[:,1]>.53),'Displacement would invert selected region')
    before=n[active].astype(float)
    after=before-grad*(before[:,1]/(1.+grad[:,1]))[:,None]
    length=np.linalg.norm(after,axis=1)
    require(np.all(length>1e-6),'Invalid normal near chin')
    normal[active]=after/length[:,None]
    return new,normal

def neck_islands(m,tip,w):
    # A newly exposed disconnected AutoFace speck behind the chin must use the neck UV0.
    if len(m.prims)!=2 or [m.g['materials'][i['material']].get('name') for i in m.prims]!=['AutoBody','AutoFace']:
        return {},[]
    p=m.vertices(1,'POSITION');t=m.triangles(1);q=(p-tip)/w
    idx=np.unique(key(p),return_inverse=True)[1].ravel()
    a=idx[t.ravel()];b=idx[np.roll(t,1,axis=1).ravel()]
    _,l=connected_components(coo_matrix((np.ones(len(a),'u1'),(a,b)),shape=(idx.max()+1,)*2),directed=False)
    lab=l[idx[t[:,0]]];count=np.bincount(lab)
    near=(abs(q[:,0])<.12)&(abs(q[:,1])<.055)&(q[:,2]<-.18)&(q[:,2]>-.52)
    keep=np.ones(len(t),bool);extra=[]
    for group in np.unique(lab[(count[lab]<=8)&near[t].all(1)]):
        ids=np.flatnonzero(lab==group)
        if not near[t[ids]].all():continue
        remap={}
        for j in np.unique(t[ids]):
            matches=np.flatnonzero((m.vertices(0,'POSITION')==p[j]).all(1))
            for k in ('TEXCOORD_0','JOINTS_0','WEIGHTS_0'):
                if k in m.prims[0]['attributes']:
                    matches=matches[(m.vertices(0,k)[matches]==m.vertices(1,k)[j]).all(1)]
            if len(matches)!=1:break
            remap[j]=matches[0]
        else:
            extra.extend([[remap[j] for j in row] for row in t[ids]])
            keep[ids]=False
    if not extra:return {},[]
    body=m.triangles(0)
    require(np.max(extra)<=np.iinfo(body.dtype).max,'Index overflow')
    return {m.prims[0]['indices']:np.vstack([body,np.asarray(extra,dtype=body.dtype)]),
            m.prims[1]['indices']:t[keep]},np.flatnonzero(~keep).tolist()

def encode(m,changes,indices):
    binary=bytearray(m.raw)
    for accessor,arr in changes.items():
        a=m.g['accessors'][accessor];v=m.g['bufferViews'][a['bufferView']]
        off=v.get('byteOffset',0)
        for field,fn in [('min',np.min),('max',np.max)]:
            if field in a:a[field]=fn(arr,axis=0).tolist()
        binary[off:off+arr.nbytes]=arr.tobytes()
    if indices:
        replaced={}
        for i,t in indices.items():
            a=m.g['accessors'][i];k=a['bufferView']
            require(not a.get('byteOffset') and len(m.view(k))==m.attr(i).nbytes and 'sparse' not in a and sum(g.get('bufferView')==k for g in m.g['accessors'])==1,'Dedicated packed indices needed')
            replaced[k]=t.tobytes()
            a.update(count=t.size,min=[int(t.min())],max=[int(t.max())])
        old=binary;binary=bytearray()
        for k,v in enumerate(m.g['bufferViews']):
            offset=v.get('byteOffset',0)
            chunk=replaced[k] if k in replaced else old[offset:offset+v['byteLength']]
            binary.extend(bytes(-len(binary)%4))
            v.update(byteOffset=len(binary),byteLength=len(chunk))
            binary.extend(chunk)
        binary.extend(bytes(-len(binary)%4))
        m.g['buffers'][0]['byteLength']=len(binary)
    hdr=json.dumps(m.g,ensure_ascii=False,separators=(',',':'),allow_nan=False).encode('utf8')
    hdr+=b' '*(-len(hdr)%4)
    return struct.pack('<4sIII4s',b'glTF',2,28+len(hdr)+len(binary),len(hdr),b'JSON')+hdr+struct.pack('<I4s',len(binary),b'BIN\0')+binary

def check_local(m,changes,groups):
    bounds=[]
    for ids,v in groups:
        p=m.attr(ids[0]);new=changes[ids[0]]
        active=(p[:,1]!=new[:,1])
        for j,part in enumerate(m.prims):
            if part['attributes']['POSITION']!=ids[0]:continue
            t=m.triangles(j);t=t[active[t].any(axis=1)]
            if len(t)==0:continue
            def measures(q):
                a=q[t].astype(float);e=a-np.roll(a,1,axis=1)
                return np.cross(e[:,0],e[:,1]),np.linalg.norm(e,axis=2)
            n,l=measures(p);nn,ll=measures(new)
            norm=np.linalg.norm(n,axis=1)
            require(np.all(norm>0) and np.all((n*nn).sum(1)>0),'Degenerate or flipped triangle in chin')
            area=np.linalg.norm(nn,axis=1)/norm;edge=ll/l
            require(np.min(edge)>.50 and np.max(edge)<1.7 and np.min(area)>.42 and np.max(area)<1.75,'Excessive deformation')
            bounds.append(dict(primitive=j,triangles=len(t),area_ratio=[float(area.min()),float(area.max())],edge_ratio=[float(edge.min()),float(edge.max())]))
    return bounds

def process(src,out,strength=1.,partition=None,analyze=False):
    src=Path(src);out=Path(out)
    require(0<=strength<=1,'Strength must be in [0,1]')
    require(not out.exists(),'Use a fresh output directory')
    m=Model(src);streams=node_check(m)
    w,seed,mode=locate(m,partition)
    groups,points,tri=local_component(m,streams,w,seed)
    tip,pre=trace(points,tri,w,seed)
    base=amount(pre);amp=strength*base
    # Keep depth anchored to the front of the lowest tip even with a long, flat under-chin.
    tip[2]=max(seed[2],tip[2])
    curved,_=warp(points,None,w,tip,amp)
    _,after=trace(curved,tri,w,seed)
    require(amp==0 or (after['angle_deg'][0]>=pre['angle_deg'][0] and max(after['angle_deg'])<170),'Contour test failed')
    result=dict(schema='FaceLab.Chin/1',source_sha256=m.hash,localization=mode,face_width_m=float(w),
        center_m=tip.tolist(),strength=strength,automatic_lift_mm=1000*w*base,planned_lift_mm=1000*w*amp,
        state='analyzed' if analyze else 'adjusted' if amp>0 else 'unchanged',before=pre,planned=after,axis='+Y',
        reason='strength_zero' if strength==0 else 'already_soft' if base==0 else 'round_tip')
    indices,ids_to_body=neck_islands(m,tip,w) if amp else ({},[])
    result['neck_triangle_ids_to_body']=ids_to_body
    if not analyze:
        if amp:
            changes={};counts=[]
            for ids,v in groups:
                p,n=[m.attr(j) for j in ids]
                new,nn=warp(p[v],n[v],w,tip,amp)
                for i,orig,upd in zip(ids,[p,n],[new,nn]):
                    a=orig.copy();a[v]=upd;changes[i]=a
                counts.append(int(np.count_nonzero(new[:,1]!=p[v,1])))
            result['changed_vertex_records']=sum(counts)
            result['primitives']=check_local(m,changes,groups)
            binary=encode(m,changes,indices)
        else:
            binary=src.read_bytes();result['changed_vertex_records']=0
        result['output_sha256']=digest(binary)
    require(digest(src.read_bytes())==m.hash,'Source changed during run')
    out.mkdir(parents=True,exist_ok=False)
    if not analyze:(out/'Aoi.glb').write_bytes(binary)
    (out/'chin.json').write_text(json.dumps(result,indent=2,allow_nan=False),encoding='utf8')
    return result

if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--input',type=Path,required=True)
    ap.add_argument('--partition',type=Path)
    ap.add_argument('--out',type=Path,required=True)
    ap.add_argument('--strength',type=float,default=1.)
    ap.add_argument('--analyze',action='store_true')
    a=ap.parse_args()
    r=process(a.input,a.out,a.strength,a.partition,a.analyze)
    print(r['state'],r['planned_lift_mm'],r['before']['angle_deg'],r['planned']['angle_deg'])
