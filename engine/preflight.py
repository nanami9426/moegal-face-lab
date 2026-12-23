"""Check a simple glTF binary. Repair only referenced zero normals from well-defined triangle winding."""
from pathlib import Path
import json, struct, hashlib, argparse
import numpy as np
def require(flag,why):
    if not flag: raise ValueError(why)
def digest(b):return hashlib.sha256(b).hexdigest()
def prepare(src,out):
    data=src.read_bytes()
    require(data[:4]==b'glTF' and struct.unpack_from('<II',data,4)==(2,len(data)),'Expected GLB 2')
    js=struct.unpack_from('<I',data,12)[0]
    g=json.loads(data[20:20+js]); start=28+js
    require(data[start-4:start]==b'BIN\0' and len(g['buffers'])==1 and 'uri' not in g['buffers'][0],'Embedded buffer required')
    require(len(g['meshes'])==1 and len(g['meshes'][0]['primitives'])==1,'Expected one mesh and one primitive')
    p=g['meshes'][0]['primitives'][0]
    require(p.get('mode',4)==4,'Expected triangles')
    def array(i,kind):
        a=g['accessors'][i];v=g['bufferViews'][a['bufferView']]
        require(not v.get('byteStride') and not a.get('sparse') and a['type']==kind and v.get('buffer',0)==0,'Unexpected accessor layout')
        w=3 if kind=='VEC3' else 1
        require(a['componentType']==(5126 if w==3 else 5125),'Expected packed float3 or uint32')
        offset=start+v.get('byteOffset',0)+a.get('byteOffset',0)
        require(a.get('byteOffset',0)+a['count']*w*4<=v['byteLength'],'Invalid accessor bounds')
        return np.frombuffer(data,'<f4' if w==3 else '<u4',w*a['count'],offset).reshape(-1,3),offset
    xyz,_=array(p['attributes']['POSITION'],'VEC3')
    ni=p['attributes']['NORMAL'];normals,off=array(ni,'VEC3')
    t,_=array(p['indices'],'SCALAR')
    require(t.max()<len(xyz) and xyz.shape==normals.shape and np.isfinite(xyz).all() and np.isfinite(normals).all(),'Bad mesh data')
    vi=g['accessors'][ni]['bufferView']
    require(sum(a.get('bufferView')==vi for a in g['accessors'])==1 and all(j==vi or start+v.get('byteOffset',0)+v['byteLength']<=off or start+v.get('byteOffset',0)>=off+normals.nbytes for j,v in enumerate(g['bufferViews'])),'Shared normal data')
    norm=np.linalg.norm(normals,axis=1)
    require(np.all((norm==0)|(abs(norm-1)<5e-4)),'Unexpected non-unit normal')
    zero=np.flatnonzero(norm==0)
    touched=np.zeros(len(norm),bool);touched[t]=True
    used=zero[touched[zero]]
    result=bytearray(data); patch=[]
    if len(used):
        mark=np.zeros(len(norm),bool); mark[used]=True
        fi=np.flatnonzero(mark[t].any(1));tri=t[fi]
        v=xyz[tri].astype('f8')
        cross=np.cross(v[:,1]-v[:,0],v[:,2]-v[:,0])
        for i in used:
            mask=(tri==i).any(1)
            n=cross[mask].sum(0)
            length=np.linalg.norm(n)
            require(length>0 and length>np.linalg.norm(cross[mask],axis=1).sum()*.05,'Unstable incident face winding at '+str(i))
            new=(n/length).astype('<f4')
            require(np.all(cross[mask]@new>=0),'Conflicting incident normals')
            j=off+int(i)*12
            result[j:j+12]=new.tobytes()
            patch.append(dict(vertex=int(i),faces=fi[mask].tolist(),xyz=xyz[i].tolist(),unit_normal=new.tolist(),double_area=length))
    require(all(any(off+int(i)*12<=j<off+int(i)*12+12 for i in used) for j in np.flatnonzero(np.frombuffer(data,'u1')!=np.frombuffer(result,'u1'))),'Out-of-range byte edit')
    out.mkdir(exist_ok=False,parents=True)
    (out/'Source.glb').write_bytes(result)
    report=dict(source=src.name,sha256=digest(data),prepared_sha256=digest(result),vertices=len(xyz),triangles=len(t),bounds=[xyz.min(0).tolist(),xyz.max(0).tolist()],zero_normal_count=len(zero),unused_zero_normals=len(zero)-len(used),repairs=patch)
    (out/'preflight.json').write_text(json.dumps(report,indent=2),encoding='utf8')
    print('Prepared',len(t),'triangles, repaired',len(patch),'referenced normals')
if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('--input',type=Path,required=True)
    p.add_argument('--out',type=Path,required=True)
    opt=p.parse_args()
    prepare(opt.input,opt.out)
