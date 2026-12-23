"""Run with Blender in background. Use --src for the textured geometry.
Use --rig for the skeleton and weight samples.
"""
import json, math, struct, sys, subprocess, hashlib, argparse, copy
from pathlib import Path
import numpy as np

HERE=Path(__file__).resolve().parent
TYPE={5121:'u1',5123:'<u2',5125:'<u4',5126:'<f4'}
WIDTH={'SCALAR':1,'VEC2':2,'VEC3':3,'VEC4':4,'MAT4':16}

class Model:
    def __init__(self,path):
        b=Path(path).read_bytes()
        assert b[:4]==b'glTF' and len(b)==struct.unpack_from('<I',b,8)[0]
        n=struct.unpack_from('<I',b,12)[0]
        self.g=json.loads(b[20:20+n])
        self.raw=memoryview(b)[28+n:]
        self.prims=self.g['meshes'][0]['primitives']
        self.hash=hashlib.sha256(b).hexdigest()
    def view(self,idx):
        v=self.g['bufferViews'][idx]
        assert not v.get('byteStride')
        off=v.get('byteOffset',0)
        return self.raw[off:off+v['byteLength']]
    def attr(self,i):
        a=self.g['accessors'][i]
        dt=TYPE[a['componentType']]
        n,w=a['count'],WIDTH[a['type']]
        if 'sparse' in a:
            assert 'bufferView' not in a
            ar=np.zeros((n,w),dt)
            s=a['sparse']
            indices=np.frombuffer(self.view(s['indices']['bufferView']),TYPE[s['indices']['componentType']])
            ar[indices]=np.frombuffer(self.view(s['values']['bufferView']),dt).reshape(-1,w)
            return ar
        return np.frombuffer(self.view(a['bufferView']),dt,n*w,a.get('byteOffset',0)).reshape(n,w)
    def vertices(self,primitive,semantic):
        return self.attr(self.prims[primitive]['attributes'][semantic])
    def triangles(self,primitive):
        return self.attr(self.prims[primitive]['indices']).reshape(-1,3)


class Writer:
    def __init__(self,source,rig):
        self.raw=bytearray()
        self.g=g=dict(asset=dict(version="2.0",generator="FaceLab / meshoptimizer / Blender"),
          scene=0,scenes=copy.deepcopy(rig.g['scenes']),nodes=copy.deepcopy(rig.g['nodes']),
          skins=copy.deepcopy(rig.g['skins']),meshes=[dict(name='Aoi',primitives=[])],
          materials=[],samplers=source.g['samplers'],textures=[],images=[],accessors=[],bufferViews=[])
        for n in g['nodes']:
            if n.get('mesh')==0:
                n.pop('weights',None)
                n['name']='Aoi'
        skin=g['skins'][0]
        skin['inverseBindMatrices']=self.accessor(rig.attr(skin['inverseBindMatrices']),'MAT4',5126,None)
        for p in source.prims:
            mat=copy.deepcopy(source.g['materials'][p['material']])
            pbr=mat['pbrMetallicRoughness']
            for info in [pbr['baseColorTexture'],pbr.get('metallicRoughnessTexture'),mat.get('normalTexture')]:
                if info is None:continue
                tex=copy.deepcopy(source.g['textures'][info['index']])
                image=copy.deepcopy(source.g['images'][tex['source']])
                image['bufferView']=self.view(source.view(image['bufferView']))
                tex['source']=len(g['images']);g['images'].append(image)
                info['index']=len(g['textures']);g['textures'].append(tex)
            g['materials'].append(mat)
        assert [m['name'] for m in g['materials']]==['AutoBody','AutoFace']
    def view(self,data,target=None):
        self.raw.extend(bytes(-len(self.raw)%4))
        item=dict(buffer=0,byteOffset=len(self.raw),byteLength=len(data))
        self.raw.extend(data)
        if target:item['target']=target
        self.g['bufferViews'].append(item)
        return len(self.g['bufferViews'])-1
    def accessor(self,val,kind,component=5126,target=34962,limits=False):
        a=np.ascontiguousarray(val,dtype=TYPE[component]).reshape(-1,WIDTH[kind])
        assert len(a) and np.isfinite(a).all()
        item=dict(bufferView=self.view(a.tobytes(),target),componentType=component,count=len(a),type=kind)
        if limits:item.update(min=a.min(0).tolist(),max=a.max(0).tolist())
        self.g['accessors'].append(item)
        return len(self.g['accessors'])-1
    def surface(self,material,tri,attrs):
        a={}
        for key,values in attrs.items():
            a[key]=self.accessor(values,'VEC'+str(values.shape[1]),5121 if key=='JOINTS_0' else 5126,
                                 limits=key=='POSITION')
        i=self.accessor(tri,'SCALAR',5125 if tri.max()>65535 else 5123,34963,True)
        self.g['meshes'][0]['primitives'].append(dict(attributes=a,indices=i,material=material,mode=4))
    def save(self,file):
        self.raw.extend(bytes(-len(self.raw)%4))
        self.g['buffers']=[dict(byteLength=len(self.raw))]
        meta=json.dumps(self.g,ensure_ascii=False,separators=(',',':'),allow_nan=False).encode()
        meta+=b' '*(-len(meta)%4)
        with file.open('wb') as f:
            f.write(struct.pack('<4sIII4s',b'glTF',2,28+len(meta)+len(self.raw),len(meta),b'JSON'))
            f.write(meta)
            f.write(struct.pack('<I4s',len(self.raw),b'BIN\0'))
            f.write(self.raw)


def nearest_weights(rig,positions,face_y,stats):
    from mathutils.kdtree import KDTree
    joints=rig.g['skins'][0]['joints']
    names=[rig.g['nodes'][i]['name'] for i in joints]
    head=names.index('Head')
    # The first source primitive is the body. The second contributes
    # wrist/hand weight samples only, with no material or geometry transfer.
    def stack(k):
        return np.concatenate([rig.vertices(i,k) for i in (0,1)])
    P=stack('POSITION');J=stack('JOINTS_0');W=stack('WEIGHTS_0')
    keep=P[:,1]<face_y+.01
    P,J,W=P[keep],J[keep],W[keep]
    kd=KDTree(len(P))
    for i,p in enumerate(P.tolist()):kd.insert(p,i)
    kd.balance()
    # A positional weld for evaluating the weights only. Position,
    # split-normal and UV discontinuities stay intact on both primitives.
    unique,back=np.unique(positions,axis=0,return_inverse=True)
    lower=np.flatnonzero(unique[:,1]<face_y)
    ids=np.zeros((len(lower),4),dtype=np.int32)
    dist=np.zeros((len(lower),4),dtype=np.float32)
    for j,p in enumerate(unique[lower].tolist()):
        hits=kd.find_n(p,4)
        for i,(_,index,d) in enumerate(hits):
            ids[j,i]=index
            dist[j,i]=d
    blends=1./(dist*dist+1e-12)
    blends/=blends.sum(1,keepdims=True)
    scores=np.zeros((len(unique),len(joints)),'f4')
    scores[:,head]=1
    scores[lower,head]=0
    np.add.at(scores,(lower[:,None,None],J[ids]),W[ids]*blends[:,:,None])
    best=np.argsort(-scores,axis=1,kind='stable')[:,:4].astype('u1')
    w=np.take_along_axis(scores,best,axis=1)
    w[w<1.e-5]=0
    w/=w.sum(1,keepdims=True)
    best[w==0]=0
    assert np.max(np.abs(w.sum(1)-1))<2e-6
    stats['skin']=dict(joints=names,rigid_head_min_y=float(face_y),influence_limit=4,
        nearest_distance_quantiles=np.quantile(dist.min(1),[.5,.95,.99,1]).tolist(),
        weights_per_joint={name:int(np.sum((best==i)&(w>0))) for i,name in enumerate(names)})
    return best[back.ravel()],w[back.ravel()]


def main():
    import bpy
    assert bpy.app.background
    ap=argparse.ArgumentParser()
    ap.add_argument('--src',type=Path,required=True,help='Textured two-material GLB')
    ap.add_argument('--rig',type=Path,default=HERE.parents[2]/'outputs/Aoi.glb')
    ap.add_argument('--out',type=Path,default=HERE)
    ap.add_argument('--target',type=int,default=208000)
    args=ap.parse_args(sys.argv[sys.argv.index('--')+1:] if '--' in sys.argv else [])
    args.out.mkdir(exist_ok=True,parents=True)
    dest=args.out/'Aoi.glb'
    assert dest.resolve() not in (args.src.resolve(),args.rig.resolve())
    indices=args.out/'body.bin'
    subprocess.run(['node',str(HERE/'simplify.mjs'),str(args.src),str(indices),str(args.target)],check=True)
    source,rig=Model(args.src),Model(args.rig)
    out=Writer(source,rig)
    tris=[np.fromfile(indices,'<u4').reshape(-1,3),source.triangles(1)]
    stats=dict(source=source.hash,skeleton=rig.hash,blender=bpy.app.version_string,
        budget=json.loads(Path(str(indices)+'.json').read_text()),surfaces=[])
    reduced=[np.unique(t,return_inverse=True) for t in tris]
    all_ids=np.concatenate([item[0] for item in reduced])
    xyz=source.vertices(0,'POSITION')
    face_y=xyz[reduced[1][0],1].min()
    j,w=nearest_weights(rig,xyz[all_ids],face_y,stats)
    offset=0
    for i,(ids,inv) in enumerate(reduced):
        attrs={key:source.vertices(i,key)[ids] for key in source.prims[i]['attributes']}
        attrs['JOINTS_0']=j[offset:offset+len(ids)]
        attrs['WEIGHTS_0']=w[offset:offset+len(ids)]
        t=inv.reshape(-1,3)
        if i==1:
            assert np.all(attrs['WEIGHTS_0'][:,0]==1)
            assert np.all(attrs['JOINTS_0'][:,0]==stats['skin']['joints'].index("Head"))
        out.surface(i,t,attrs)
        stats['surfaces'].append(dict(material=out.g['materials'][i]['name'],vertices=len(ids),triangles=len(t)))
        offset+=len(ids)
    temp=dest.with_suffix('.part')
    out.save(temp)
    check=Model(temp)
    for i,t in enumerate(tris):
        for k in source.prims[i]['attributes']:
            assert np.array_equal(check.vertices(i,k)[check.triangles(i)],source.vertices(i,k)[t])
    stats.update(verified_surface_attributes=True,bytes=temp.stat().st_size,sha256=check.hash)
    temp.replace(dest)
    (args.out/'mesh.json').write_text(json.dumps(stats,indent=2,ensure_ascii=False),encoding='utf8')
    print('Ready',stats['surfaces'],stats['bytes'],flush=True)

if __name__=='__main__':main()
