"""FaceLab eye shading. Patch only the dense, dedicated AutoFace NORMAL accessor."""
from pathlib import Path
import argparse, hashlib, json, sys
import numpy as np
sys.dont_write_bytecode=True
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
from build import Model

def require(ok, message):
    if not ok:
        raise ValueError(message)

def sha(b):
    return hashlib.sha256(b).hexdigest()

def unit(x):
    lengths=np.linalg.norm(x,axis=-1,keepdims=True)
    require(np.isfinite(lengths).all() and (lengths>1e-8).all(), 'Degenerate normal')
    return x/lengths

def key(x):
    return np.ascontiguousarray(x).view(np.dtype((np.void, 12))).ravel()

def guard(m):
    # Collapse UV0 duplicates only in a temporary topology map, never in the GLB.
    f=m.vertices(1,'POSITION')
    pos,reps,inv=np.unique(key(f),return_index=True,return_inverse=True)
    inv=inv.ravel()
    uv=m.vertices(1,'TEXCOORD_1')
    require(np.array_equal(uv,uv[reps][inv]), 'Inconsistent UV1 at coincident positions')
    t=inv[m.triangles(1)]
    e,n=np.unique(np.sort(np.vstack([t[:,[0,1]],t[:,[1,2]],t[:,[2,0]]]),axis=1),axis=0,return_counts=True)
    shared=np.isin(pos,key(m.vertices(0,'POSITION')))
    locked=shared.copy()
    locked[e[n!=2].ravel()]=True
    fade=np.ones(len(pos))
    fade[e[locked[e].any(1)].ravel()]=.5
    fade[locked]=0.
    return fade[inv],dict(open_or_nonmanifold_edges=int((n!=2).sum()),shared_position_count=int(shared.sum()),
                          locked_positions=int(locked.sum()),locked_records=int(locked[inv].sum()),
                          one_ring_records=int((fade[inv]==.5).sum()))

def extent(x):
    return [x.min(axis=0).tolist(),x.max(axis=0).tolist()]

def angle(a,b):
    return np.rad2deg(np.arctan2(np.linalg.norm(np.cross(a,b),axis=-1),np.sum(a*b,axis=-1)))

def stats(v):
    return {label:float(q) for label,q in zip(('min','p50','p95','max'),np.percentile(v,[0,50,95,100]))}

def patch(source,eyes,dest,strength):
    require(0.<strength<=1., 'Expected strength in (0,1]')
    m=Model(source)
    require(len(m.g['meshes'])==1 and [m.g['materials'][p['material']]['name'] for p in m.prims]==['AutoBody','AutoFace'],'Expected a two-material character mesh')
    require(m.g['materials'][m.prims[1]['material']]['pbrMetallicRoughness']['baseColorTexture'].get('texCoord')==1,'Expected UV1')
    i=m.prims[1]['attributes']['NORMAL']
    a=m.g['accessors'][i]
    vi=a['bufferView']
    v=m.g['bufferViews'][vi]
    require('sparse' not in a and not a.get('byteOffset') and not v.get('byteStride') and a['componentType']==5126 and a['type']=='VEC3' and v['byteLength']==12*a['count'] and sum(q.get('bufferView')==vi for q in m.g['accessors'])==1,'Expected dedicated packed normals')
    require(all(j!=i for j in m.prims[0]['attributes'].values()),'Shared normal stream')
    start=v.get('byteOffset',0)
    end=start+v['byteLength']
    for j,q in enumerate(m.g['bufferViews']):
        offset=q.get('byteOffset',0)
        require(j==vi or offset>=end or offset+q['byteLength']<=start,'Overlapping buffer views')
    meta=json.loads(eyes.read_bytes())
    canvas=np.asarray(meta['canvas_px'],dtype=np.float64)
    uv=m.vertices(1,'TEXCOORD_1')
    px=uv*canvas
    f=m.vertices(1,'POSITION')
    t=m.triangles(1)
    original=m.vertices(1,'NORMAL')
    new=original.copy()
    N=original.astype('f8')
    fade,protection=guard(m)
    report=dict(source_sha256=m.hash,eyes_sha256=sha(eyes.read_bytes()),strength=strength,canvas_px=canvas.tolist(),
        model_bounds_m=extent(np.vstack([f,m.vertices(0,'POSITION')])),axes='glTF +X screen right, +Y up, +Z front',
        face_records=len(f),face_unique_positions=len(np.unique(key(f))),face_triangles=len(t),guard=protection,
        mask=dict(center=[.5,.28],radii=[.93,1.37],feather=.28,boundary_factor=0,one_ring_factor=.5),regions={})
    mask=np.zeros(len(f),bool)
    for side,x in [('R',-.18),('L',.18)]:
        l,top,w,h=meta['crops'][side+'_white']
        require(0<=l<l+w<=canvas[0] and 0<=top<top+h<=canvas[1], 'Invalid eye crop')
        center=[l+.5*w,top+.28*h]
        d=np.linalg.norm((px-center)/[.93*w,1.37*h],axis=1)
        a=np.clip((1-d)/.28,0,1)
        weight=a*a*(3.-2.*a)*fade*strength
        ok=weight>0
        core=(d<=.72)&(fade==1)
        require(core.any() and not (ok&mask).any(),'Missing or overlapping eye cores')
        mask|=ok
        target=unit(np.array([x,0.,1.]))
        alpha=weight[ok,None]
        new[ok]=unit((1-alpha)*N[ok]+alpha*target)
        report['regions'][side]=dict(white_crop_xywh=[l,top,w,h],center_px=center,target_gltf=target.tolist(),
            inside_ellipse=int((d<1).sum()),locked_inside=int(((d<1)&(fade==0)).sum()),
            selected_records=int(ok.sum()),selected_corners=int(ok[t].sum()),core_records=int(core.sum()),
            bounds_m=extent(f[ok]),bounds_uv1=extent(uv[ok]),core_before_target_deg=stats(angle(N[core],target)),
            core_after_target_deg=stats(angle(new[core].astype('f8'),target)))
    changed=(new!=original).any(1)
    require(changed.any() and not (changed&(fade==0)).any() and not (changed&~mask).any(),'Illegal changed region')
    report.update(changed_records=int(changed.sum()),changed_corners=int(changed[t].sum()),triangles_touched=int(changed[t].any(1).sum()),
                  changed_unique_positions=len(np.unique(key(f[changed]))),guard_changes=int(changed[fade==0].sum()),
                  angle_change_deg=stats(angle(N[changed],new[changed].astype('f8'))),
                  max_unit_error=float(np.abs(np.linalg.norm(new.astype('f8'),axis=1)-1).max()))
    require(report['max_unit_error']<1.e-5,'Normal length')
    raw=source.read_bytes()
    require(sha(raw)==m.hash,'Input changed during processing')
    base=len(raw)-len(m.raw)
    lo,hi=base+start,base+end
    require(raw[lo:hi]==original.tobytes(),'Unexpected GLB layout')
    require(dest.resolve()!=source.resolve() and (not dest.exists() or not dest.samefile(source)),'Refusing in-place edit')
    dest.parent.mkdir(parents=True,exist_ok=True)
    dest.write_bytes(raw[:lo]+new.tobytes()+raw[hi:])
    out=dest.read_bytes()
    require(out[:lo]==raw[:lo] and out[hi:]==raw[hi:] and out[lo:hi]==new.tobytes(),'GLB byte check failed')
    report.update(result_sha256=sha(out),face_normal_byte_range=[lo,hi],outside_normals_sha256=sha(raw[:lo]+raw[hi:]),outside_normals_byte_identical=True)
    (dest.parent/'normals.json').write_text(json.dumps(report,indent=2,allow_nan=False),encoding='utf8')
    return report

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--input',type=Path,required=True)
    p.add_argument('--eyes',type=Path,required=True)
    p.add_argument('--out',type=Path,required=True)
    p.add_argument('--strength',type=float,default=1.)
    a=p.parse_args()
    report=patch(a.input,a.eyes,a.out/'Aoi.glb',a.strength)
    print('PASS GLB',report['result_sha256'],report['changed_records'],'changed records')
