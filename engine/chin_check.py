"""Read-only structural and local geometry diff for two dual-material GLBs."""
from pathlib import Path
import argparse,hashlib,json,struct
import numpy as np

def digest(b):
    return hashlib.sha256(b).hexdigest()

class Model:
    def __init__(self,path):
        bits=path.read_bytes()
        magic,version,size,n,kind=struct.unpack_from('<4sIII4s',bits)
        if magic!=b'glTF' or version!=2 or size!=len(bits) or kind!=b'JSON':
            raise ValueError('Expected GLB 2')
        self.sha=digest(bits)
        self.g=json.loads(bits[20:20+n])
        self.bin=memoryview(bits)[28+n:]
        self.parts=self.g['meshes'][0]['primitives']
        if len(self.parts)!=2:raise ValueError('Expected two primitives')
    def view(self,i):
        v=self.g['bufferViews'][i]
        a=v.get('byteOffset',0)
        return self.bin[a:a+v['byteLength']]
    def read(self,i):
        a=self.g['accessors'][i]
        width={'SCALAR':1,'VEC2':2,'VEC3':3,'VEC4':4,'MAT4':16}[a['type']]
        dtype=np.dtype({5126:'<f4',5125:'<u4',5123:'<u2',5121:'u1'}[a['componentType']])
        if 'sparse' in a:raise ValueError('Dense game GLB expected')
        v=self.g['bufferViews'][a['bufferView']]
        return np.ndarray((a['count'],width),dtype,buffer=self.view(a['bufferView']),
             offset=a.get('byteOffset',0),strides=(v.get('byteStride',dtype.itemsize*width),dtype.itemsize))
    def attr(self,i,key):return self.read(self.parts[i]['attributes'][key])
    def triangles(self,i):return self.read(self.parts[i]['indices']).reshape(-1,3)
    def images(self):return [digest(self.view(v['bufferView'])) for v in self.g['images']]

def stats(x):
    if not x.size:return None
    return dict(zip(['min','p01','median','p95','p99','max'],np.percentile(x,[0,1,50,95,99,100]).tolist()))

def bounds(x):
    return [x.min(0).tolist(),x.max(0).tolist()] if len(x) else None

def length(x):return np.linalg.norm(x,axis=-1)

def dot(a,b):return np.sum(a*b,axis=-1)

def angle(a,b):
    return np.rad2deg(np.arctan2(length(np.cross(a,b)),dot(a,b)))

def key(p):return np.ascontiguousarray(p,dtype='<f4').view(np.dtype((np.void,12))).ravel()

def borders(t,n):
    a=t.ravel().astype('i8')
    b=np.roll(t,-1,axis=1).ravel()
    e,c=np.unique(np.minimum(a,b)*n+np.maximum(a,b),return_counts=True)
    return e[c==1],int((c>2).sum()),int((a==b).sum())

def ratio_stats(a,b):
    good=a>0
    r=b[good]/a[good]
    return dict(ratio=stats(r),before_zero=int((~good).sum()),after_zero=int((b<=0).sum()),
                outside_0_5_to_2=int(((r<.5)|(r>2)).sum()),max_abs_delta=float(np.max(abs(b-a),initial=0)))

def audit(a,b):
    errors=[]
    warnings=[]
    def require(cond,code):
        if not cond:errors.append(code)
        return bool(cond)
    info=dict(before_sha256=a.sha,after_sha256=b.sha,issues=errors,warnings=warnings,
              scope='glTF meters, X right Y up Z forward. Areas mm². Edges mm. Ratios after / before.',
              parts={})
    fixed=['nodes','skins','scenes','scene','materials','samplers','textures','images']
    info['same_metadata']={k:require(a.g.get(k)==b.g.get(k),'metadata '+k) for k in fixed}
    info['image_sha256']=b.images()
    info['images_exact']=require(a.images()==b.images(),'embedded images changed')
    def ibm(m):return m.read(m.g['skins'][0]['inverseBindMatrices'])
    info['inverse_bind_exact']=require(np.array_equal(ibm(a),ibm(b)),'inverse bind matrices')
    # Permit only removal of an isolated tiny patch when the same oriented corners,
    # UV0 and skin have been appended at the end of the body primitive.
    old,face=a.triangles(0),a.triangles(1)
    new,remaining=b.triangles(0),b.triangles(1)
    transfer=len(new)-len(old)
    moved_faces=False
    if 0<transfer<=16 and len(face)-len(remaining)==transfer and np.array_equal(old,new[:len(old)]):
        old_ids=np.ascontiguousarray(face).view('V'+str(face.itemsize*3)).ravel()
        rest_ids=np.ascontiguousarray(remaining).view(old_ids.dtype).ravel()
        drop=~np.isin(old_ids,rest_ids)
        if drop.sum()==transfer and np.array_equal(face[~drop],remaining):
            f=face[drop];d=new[len(old):]
            isolated=not np.intersect1d(key(a.attr(1,'POSITION')[f.ravel()]),key(a.attr(1,'POSITION')[face[~drop].ravel()])).size
            identity=all(np.array_equal(a.attr(1,k)[f],a.attr(0,k)[d]) for k in ('POSITION','TEXCOORD_0','JOINTS_0','WEIGHTS_0'))
            stable=np.array_equal(b.attr(0,'POSITION')[d],a.attr(0,'POSITION')[d])
            moved_faces=bool(isolated and identity and stable)
            info['material_transfer']=dict(verified=moved_faces,face_triangle_ids=np.flatnonzero(drop).tolist(),
                isolated=isolated,unchanged_geometry_and_winding=identity and stable)
    pa=[];pb=[];tri=[]
    for i,name in enumerate(('AutoBody','AutoFace')):
        x,y=a.parts[i],b.parts[i]
        mat=b.g['materials'][y['material']]
        require(x['material']==y['material'] and mat['name']==name and x.get('mode',4)==y.get('mode',4)==4,name+' material')
        require(mat['pbrMetallicRoughness']['baseColorTexture'].get('texCoord',0)==i,name+' texture channel')
        keys=set(x['attributes'])
        if not require(keys==set(y['attributes']),name+' attribute set'):continue
        p,q=[m.attr(i,'POSITION').astype(float) for m in [a,b]]
        n,r=[m.attr(i,'NORMAL').astype(float) for m in [a,b]]
        t,u=a.triangles(i),b.triangles(i)
        props=info['parts'][name]={}
        props['indices_exact']=np.array_equal(t,u)
        indices_ok=require(props['indices_exact'] or moved_faces,name+' indices')
        if moved_faces:t=u
        for k in sorted(keys-{'POSITION','NORMAL'}):
            old,new=a.attr(i,k),b.attr(i,k)
            props[k+'_exact']=require(old.dtype==new.dtype and np.array_equal(old,new),name+' '+k)
        if not require(p.shape==q.shape==n.shape==r.shape and np.isfinite(q).all() and np.isfinite(r).all(),name+' invalid data') or not indices_ok:continue
        pa.append(p);pb.append(q);tri.append(t)
        j,w=b.attr(i,'JOINTS_0'),b.attr(i,'WEIGHTS_0')
        valid=len(b.g['skins'][0]['joints'])
        require((j<valid).all() and (w>=0).all() and np.max(np.abs(w.sum(1)-1))<2e-5,name+' invalid skin')
        if i==1:
            head=[b.g['nodes'][z]['name'] for z in b.g['skins'][0]['joints']].index('Head')
            require(np.all(w[j!=head]==0),'face not rigid Head')
        moved=(q!=p).any(1)
        changed=(n!=r).any(1)
        hit=moved[t].any(1)
        near=moved.copy()
        near[t[hit].ravel()]=True
        far=changed&~near
        if far.any():warnings.append(name+' normals changed beyond incident triangles')
        d=length(q-p)*1000
        norm=length(r)
        require(np.max(np.abs(norm-1))<2e-4,name+' normal length')
        ac=b.g['accessors'][y['attributes']['POSITION']]
        if 'min' in ac and 'max' in ac:require(np.allclose(bounds(q),[ac['min'],ac['max']],rtol=0,atol=1e-6),name+' stale bounds')
        props.update(vertices=len(q),triangles=len(t),moved_records=int(moved.sum()),
            moved_positions=len(np.unique(key(p[moved]))),affected_triangles=int(hit.sum()),
            moved_bounds_before_m=bounds(p[moved]),moved_bounds_after_m=bounds(q[moved]),bounds_after_m=bounds(q),
            position_delta_mm=stats(d[moved]),max_delta_mm=float(d.max()),normals_changed=int(changed.sum()),
            normals_magnitude=stats(norm),normal_change_deg=stats(angle(n[changed],r[changed])),
            normals_changed_not_moved=int((changed&~moved).sum()),normals_changed_outside_one_ring=int(far.sum()),
            normals_far_bounds_m=bounds(q[far]),unaffected_records=int((~near).sum()),
            unaffected_normals_exact=bool(not far.any()),unchanged_triangles=int((~hit).sum()))
        h=t[hit]
        def geom(v):
            e=(np.roll(v[h],-1,axis=1)-v[h])*1000
            c=np.cross(e[:,0],e[:,1])
            return c,length(c)*.5,length(e)
        ca,aa,ea=geom(p)
        cb,ab,eb=geom(q)
        valid_before=aa>0
        bad=(dot(ca,cb)<=0)&valid_before
        ids=np.flatnonzero(hit)
        props.update(triangle_rotation_deg=stats(angle(ca[valid_before],cb[valid_before])),
             flipped_or_perpendicular=int(bad.sum()),first_flipped_ids=ids[bad][:32].tolist(),
             new_degenerate=int(((ab==0)&valid_before).sum()),affected_area_mm2=ratio_stats(aa,ab),
             affected_triangle_edges_mm=ratio_stats(ea,eb),
             newly_opposed_corner_normals=int(((dot(n[h],ca[:,None,:])>0)&(dot(r[h],cb[:,None,:])<=0)).sum()))
        require(not bad.any(),name+' reversed or collapsed triangles')
        if props['affected_area_mm2']['outside_0_5_to_2'] or props['affected_triangle_edges_mm']['outside_0_5_to_2']:
            warnings.append(name+' local ratios outside [0.5, 2]')
    if len(pa)==2:
        p,q=np.vstack(pa),np.vstack(pb)
        keys,idx,inv=np.unique(key(p),return_index=True,return_inverse=True)
        inv=inv.ravel()
        split=len(pa[0])
        left,right=inv[:split],inv[split:]
        shared=np.intersect1d(left,right)
        seam=np.isin(inv,shared)
        delta=length(q-q[idx][inv])*1000
        changes=(p!=q).any(1)
        summary=dict(shared_positions=len(shared),shared_records=int(seam.sum()),
             moved_shared_positions=int(changes[idx[shared]].sum()),body_moved_off_seam=int((changes[:split]&~seam[:split]).sum()),
             max_separation_mm=float(delta[seam].max(initial=0)),
             split_shared_positions=len(np.unique(inv[seam&(delta>0)])),split_any_positions=len(np.unique(inv[delta>0])),
             max_any_split_mm=float(delta.max(initial=0)))
        info['seam']=summary
        require(not (delta>0).any(),'split coincident records')
        skin=np.hstack([np.vstack([b.attr(i,k) for i in (0,1)]) for k in ('JOINTS_0','WEIGHTS_0')])
        summary['shared_skin_equal']=require(np.array_equal(skin[seam],skin[idx[inv[seam]]]),'skin seam')
        for label,v in [('before',p),('after',q)]:
            k,iv=np.unique(key(v),return_inverse=True)
            ii=iv.ravel()
            out=[borders(part[t],len(k)) for part,t in zip((ii[:split],ii[split:]),tri)]
            summary[label]=dict(edges_per_part=[len(z[0]) for z in out],nonmanifold=[z[1] for z in out],
                                collapsed_edges=[z[2] for z in out],boundary_match=bool(np.array_equal(out[0][0],out[1][0])))
            require(summary[label]['boundary_match'] and not any(z[1] or z[2] for z in out),label+' topology')
        require(summary['before']['edges_per_part']==summary['after']['edges_per_part'],'boundary count')
        require(len(keys)==len(k),'position count')
    info['pass']=not errors
    return info

def main():
    args=argparse.ArgumentParser(description=__doc__)
    for k in ('before','after','out'):args.add_argument('--'+k,type=Path,required=True)
    opt=args.parse_args()
    report=opt.out if opt.out.suffix.lower()=='.json' else opt.out/'qa.json'
    if report.resolve() in (opt.before.resolve(),opt.after.resolve()):raise ValueError('Refusing input overwrite')
    report.parent.mkdir(parents=True,exist_ok=True)
    try:result=audit(Model(opt.before),Model(opt.after))
    except Exception as e:result={'pass':False,'issues':[type(e).__name__+': '+str(e)]}
    report.write_text(json.dumps(result,ensure_ascii=False,indent=2,allow_nan=False),encoding='utf8')
    print('PASS' if result['pass'] else 'FAIL',report,result['issues'],result.get('warnings',[]))
    raise SystemExit(0 if result['pass'] else 1)
if __name__=='__main__':main()
