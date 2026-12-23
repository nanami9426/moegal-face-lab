"""FaceLab.Shapes geometry QA. Read-only, requires Python + NumPy only.
python -B inspect_shapes.py --input Aoi.glb --out review/
"""
from pathlib import Path
import argparse,hashlib,json,struct
import numpy as np

def require(c,m):
    if not c:raise ValueError(m)

def mag(v):return np.linalg.norm(v,axis=-1)
def dot(a,b):return np.einsum('ij,ij->i',a,b)
def count(mask):return int(np.count_nonzero(mask))
def key(v):return np.ascontiguousarray(v,dtype='<f4').view(np.dtype((np.void, 12))).ravel()
def peak(v):return float(np.max(v,initial=0.))
def box(v):return [v.min(0).tolist(),v.max(0).tolist()] if len(v) else None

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

def geometry(p,t):
    a,b,c=p[t].transpose(1,0,2)
    u=b-a;v=c-a
    return u,v,np.cross(u,v)

def edges(t):
    a=t.ravel().astype('u8')
    b=np.roll(t,-1,axis=1).ravel().astype('u8')
    code=(np.minimum(a,b)<<32)+np.maximum(a,b)
    u,c=np.unique(code[a!=b],return_counts=True)
    return u[c==1],count(c>2),count(a==b)

def midpoints(p,t,ids):
    return p[t[ids]].mean(1)

def minima(B,C):
    # Find the exact minimum of 1 + B*t + C*t² on [0,1].
    end=1+B+C
    z=np.divide(-.5*B,C,out=np.zeros_like(C),where=C>0)
    z=np.clip(z,0,1)
    at=1+z*(B+C*z)
    t=np.where(end<at,1.,z)
    return np.minimum(at,end),t

def geometry_change(p,delta,t,ids):
    tri=t[ids]
    e,f,orig=geometry(p,tri)
    u,v,c2=geometry(delta,tri)
    c1=np.cross(e,v)+np.cross(u,f)
    final=orig+c1+c2
    area=mag(orig)*.5
    area1=mag(final)*.5
    valid=area>1.e-12
    # Signed projection onto the original local face normal. Distinguish a
    # true collapse from a fold turning edge-on relative to the neutral view.
    b=np.divide(dot(c1,orig),4*area**2,out=np.zeros_like(area),where=valid)
    c=np.divide(dot(c2,orig),4*area**2,out=np.zeros_like(area),where=valid)
    shortest,tmin=minima(b,c)
    flip=valid&(shortest< -1.e-7)
    endpoint=valid&((1+b+c)<-1.e-7)
    collapse=valid&(area1<1.e-10)
    # Restrict screen-space tests to initially visible front-facing triangles.
    front=valid&(orig[:,2]>.2*area)
    sx=np.divide(c1[:,2],orig[:,2],out=np.zeros_like(area),where=front)
    sy=np.divide(c2[:,2],orig[:,2],out=np.zeros_like(area),where=front)
    front_min,ftime=minima(sx,sy)
    projected=front&(front_min< -1.e-7)
    # For distinct end-position labels, record both predicates resolving true
    # at the same weight. Solving the normal-axis quadratic also locates
    # exact and near-zero geometric collapses at the projected crossing.
    def negative_interval(b,c,mask):
        # Intervals below -1e-7. Each begins after 0 because the neutral
        # projected ratio is 1. The stable expression avoids cancellation.
        a=1.+1.e-7
        det=np.sqrt(np.maximum(0.,b*b-4.*c*a))
        lower=np.divide(2.*a,det-b,out=np.ones_like(b),where=mask)
        upper=np.divide(det-b,2.*c,out=np.ones_like(b),where=mask&(c>0))
        return lower,np.minimum(upper,1.)
    lo1,hi1=negative_interval(b,c,flip)
    lo2,hi2=negative_interval(sx,sy,projected)
    simultaneous=flip&projected&(np.maximum(lo1,lo2)<np.minimum(hi1,hi2))
    interior=np.flatnonzero(flip)
    crossing=np.zeros(len(ids),bool)
    near_crossing=np.zeros(len(ids),bool)
    first=np.ones(len(ids))
    if len(interior):
        # First root of 1 + b*t + c*t² via bisection on [0, minimum].
        lo=np.zeros(len(interior))
        hi=tmin[interior].copy()
        for _ in range(38):
            mid=.5*(lo+hi)
            neg=(1+mid*(b[interior]+c[interior]*mid))<0
            hi=np.where(neg,mid,hi)
            lo=np.where(neg,lo,mid)
        first[interior]=hi
        k=hi[:,None]
        section=mag(orig[interior]+k*(c1[interior]+k*c2[interior]))/(2*area[interior])
        crossing[interior]=section<1.e-6
        near_crossing[interior]=section<.01
    # Quantization may flatten thin faces on the float32 target even where
    # the double-precision reconstruction remains open.
    fp32=(p[tri]/1000.).astype('f4')+(delta[tri]/1000.).astype('f4')
    a32,b32,c32=fp32.astype(float).transpose(1,0,2)*1000
    after32=mag(np.cross(b32-a32,c32-a32))*.5
    fp32zero=valid&(after32<=1.e-12)
    ratio=np.divide(area1,area,out=np.ones_like(area),where=valid)
    q=ratio[valid]
    # Size-weighted local evidence, not a global percentage cutoff.
    def details(mask,measure,times):
        found=np.flatnonzero(mask)
        if not len(found):return {}
        ranking=found[np.argsort(area[found]*np.abs(measure[found]))[::-1][:6]]
        centers=midpoints(p,t,ids[found])
        return dict(bbox_mm=box(centers),neutral_area_mm2=float(area[found].sum()),
            examples=[dict(triangle=int(ids[k]),center_mm=midpoints(p,t,ids[k:k+1])[0].round(5).tolist(),
                 t=round(float(times[k]),6),signed_ratio=round(float(measure[k]),7),
                 neutral_area_mm2=float(area[k]),target_area_mm2=float(area1[k])) for k in ranking])
    return dict(affected_triangles=len(ids),base_zero_affected=count(~valid),new_zero=count(collapse),
            affected_away_before=count(orig[:,2]<0),affected_away_after=count(final[:,2]<0),
            affected_back_projected_after_mm2=float(-.5*final[final[:,2]<0,2].sum()),
            new_zero_float32=count(fp32zero),dual_reversal=count(simultaneous),
            dual_reversal_area_mm2=float(area[simultaneous].sum()),
            dual_reversal_bbox_mm=box(midpoints(p,t,ids[simultaneous])),
            first_reverse_weight=float(first[flip].min()) if flip.any() else None,
            reversal_at_zero_area=count(crossing),reversal_at_below_1pct=count(near_crossing),
            flat_below_1pct=count(valid&(ratio<.01)),area_ratio_min=float(q.min()) if len(q) else None,
            area_ratio_max=float(q.max()) if len(q) else None,normal_reverse=count(flip),
            normal_reverse_end=count(endpoint),transient_only=count(flip&~endpoint),
            front_reverse=count(projected),normal_examples=details(flip,shortest,tmin),
            front_examples=details(projected,front_min,ftime) if not np.array_equal(flip,projected) else {},
            collapsed_examples=details(collapse,ratio,np.ones(len(ratio))))

def inspect(model,meta):
    m=model
    issues=[];focus=[]
    require(m.sha==meta['glb_sha256'],'shapes.json does not match this GLB')
    require(set(meta['keys'])==set(m.names) and len(set(m.names))==len(m.names),'Shape names mismatch')
    require(not any(m.mesh.get('weights',[])),'Non-neutral mesh defaults')
    face=m.slots.index('AutoFace')
    body=m.slots.index('AutoBody')
    bones=[m.g['nodes'][k]['name'] for k in m.g['skins'][0]['joints']]
    head=bones.index('Head')
    report=dict(schema='FaceLab.ShapeGeometryQA/1',glb_sha256=m.sha,units='mm, mm², glTF XYZ',bones=len(bones),
                shapes=len(m.names),primitives=m.slots,issues=issues,review=focus,neutral={},keys={})
    positions=[];raw=[];triangles=[];regions=[];joints=[];weights=[];bases=[]
    for i,part in enumerate(m.parts):
        require(len(part['targets'])==len(m.names),'Inconsistent morph list')
        p=m.attr(i,'POSITION')
        t=m.read(part['indices']).reshape(-1,3)
        j=m.attr(i,'JOINTS_0')
        w=m.attr(i,'WEIGHTS_0')
        n=m.attr(i,'NORMAL')
        require(np.isfinite(p).all() and np.isfinite(n).all() and np.isfinite(w).all(),'Nonfinite vertex attributes')
        require(t.max()<len(p) and j.max()<len(bones),'Index out of bounds')
        v=p.astype('f8')*1000
        positions.append(v);raw.append(p);triangles.append(t);joints.append(j);weights.append(w)
        panels=[z for z in meta.get('panels',[]) if int(z.get('primitive',face))==i]
        labels=np.zeros(len(p),'i4')
        names=['FaceSkin' if i==face else ('Body' if i==body else m.slots[i]+'_'+str(i))]
        for z in panels:
            a=z['offset'];b=a+z['vertices']
            require(0<=a<b<=len(p) and not labels[a:b].any(),'Bad panel range '+z['part'])
            labels[a:b]=len(names)
            names.append(z['part'])
        parts=labels[t]
        group=np.where((parts==parts[:,:1]).all(1),parts[:,0],-1)
        # The connected bridge can include ears made of three retained skin
        # vertices. A mixed-index test alone misses these triangles.
        oral=meta.get('oral',{})
        if i==face and oral.get('bridge_triangles') and 'PerioralSkin' in names:
            peri=next(z for z in panels if z['part']=='PerioralSkin')
            start=peri['offset']+int(oral['rim_vertices'])
            first_skin=np.flatnonzero((t>=start).any(1))[0]
            first_bridge=first_skin-int(oral['bridge_triangles'])
            require(first_bridge>=0,'Bridge offset')
            br=t[first_bridge:first_skin]
            require(np.all((labels[br]==0)|(labels[br]==names.index('PerioralSkin'))),'Unexpected oral bridge membership')
            group[first_bridge:first_skin]=len(names)
            names.append('OralBridge')
        if (group<0).any():
            names.append('Bridges_'+str(i))
            group[group<0]=len(names)-1
        bases.append(labels==0)
        regions.append((names,group))
        _,_,cross=geometry(v,t)
        area=mag(cross)*.5
        bad_skin=(abs(w.sum(1)-1)>2e-5)|(w<0).any(1)|((w>0).sum(1)>4)
        if i==face:bad_skin|=((j!=head)&(w>0)).any(1)
        for code,name in enumerate(names):
            sel=group==code
            vids=np.unique(t[sel])
            if not len(vids):continue
            if name in report['neutral']:raise ValueError('Duplicate region '+name)
            if 0<code<=len(panels) and panels[code-1].get('faces')!=count(sel):
                focus.append(dict(region=name,reason='manifest_face_count',expected=panels[code-1].get('faces'),actual=count(sel)))
            zero=np.flatnonzero(sel&(area<=1e-12))
            report['neutral'][name]=dict(primitive=i,vertices=len(vids),triangles=count(sel),bounds_mm=box(v[vids]),
                    zero=len(zero),near_zero=count(sel&(area>1e-12)&(area<1e-7)),min_area_mm2=float(area[sel].min()),
                    zero_triangle_ids=zero[:256].tolist(),zero_bbox_mm=box(midpoints(v,t,zero)),
                    toward_camera=count(sel&(cross[:,2]>0)),away_camera=count(sel&(cross[:,2]<0)),
                    weight_errors=count(bad_skin[vids]),max_weight_sum_error=peak(abs(w[vids].sum(1)-1)),
                    nonunit_normals=count(abs(mag(n[vids])-1)>2e-4))
            if name in ('PerioralSkin','LipRim','OralBridge','R_Brow','L_Brow','R_Eye','L_Eye','R_Upper','R_Lower','L_Upper','L_Lower'):
                back=sel&(cross[:,2]<0)
                report['neutral'][name]['back_projected_mm2']=float(-.5*cross[back,2].sum())
                if back.any():
                    focus.append(dict(region=name,reason='neutral_backfacing',count=count(back),
                                   projected_mm2=float(-.5*cross[back,2].sum())))
            if name in ('Teeth','Tongue'):
                tx=t[sel]
                bd,multi,flat=edges(tx)
                points=v[tx]-v[vids].mean(0)
                a,b,c=points.transpose(1,0,2)
                volume=float(dot(a,np.cross(b,c)).sum()/6.)
                dirs=(tx.ravel().astype('u8')<<32)+np.roll(tx,-1,axis=1).ravel()
                watertight=not (len(bd) or multi or flat) and len(np.unique(dirs))==len(dirs)
                report['neutral'][name].update(closed_consistent=bool(watertight),volume_mm3=volume)
                if not watertight or volume<=0:focus.append(dict(region=name,reason='solid_winding',volume_mm3=volume))
            if len(zero):focus.append(dict(region=name,reason='neutral_zero_area',count=len(zero)))
            if bad_skin[vids].any():issues.append(name+' inconsistent weights')
            if report['neutral'][name]['nonunit_normals']:issues.append(name+' invalid normals')
    # Determine which grids really attach to the original face. Eye, brow,
    # independent tooth/tongue solids and decorative surfaces stay separate.
    connected=['PerioralSkin','LipRim','OralCavity','OralBridge']
    attached=meta.get('oral',{}).get('bridge_triangles',0)>0
    joined=[]
    connected_names,groups=regions[face]
    if attached:
        stitched=['FaceSkin']+connected
        face_ids=np.flatnonzero(np.isin(groups,[connected_names.index(q) for q in stitched if q in connected_names]))
        tface=triangles[face][face_ids]
        bases[face][:]=False
        bases[face][tface.ravel()]=True
        for a_name,b_name,expected in [('PerioralSkin','LipRim','rim_vertices'),('LipRim','OralCavity','rim_vertices')]:
            if a_name not in connected_names or b_name not in connected_names:continue
            va, vb=[np.unique(triangles[face][groups==connected_names.index(q)]) for q in (a_name,b_name)]
            both,ii,jj=np.intersect1d(key(raw[face][va]),key(raw[face][vb]),return_indices=True)
            label=a_name+'-'+b_name
            joined.append((label,va[ii],vb[jj]))
            if len(both)!=meta['oral'][expected]:issues.append(label+' unmatched rim')
    # Weld exact base positions only in a temporary lookup. Never match the
    # independent iris, eyelid, lip or mouth surfaces solely by proximity.
    idx=[np.flatnonzero(bases[i]) for i in (body,face)]
    vals=np.vstack([raw[i][q] for i,q in zip((body,face),idx)])
    keys,reps,inv=np.unique(key(vals),return_index=True,return_inverse=True)
    inv=inv.ravel()
    left,right=inv[:len(idx[0])],inv[len(idx[0]):]
    shared=np.intersect1d(left,right)
    seam=np.isin(inv,shared)
    skin=np.vstack([np.hstack([joints[i][q],weights[i][q]]) for i,q in zip((body,face),idx)])
    skin_bad=(skin!=skin[reps[inv]]).any(1)
    borders=[]
    for i,a,q in zip((body,face),(left,right),idx):
        lookup=np.zeros(len(raw[i]),'i8')
        lookup[q]=a
        terrain=tface if i==face and attached else triangles[i][regions[i][1]==0]
        borders.append(edges(lookup[terrain]))
    report['seams']=dict(shared_positions=len(shared),skin_mismatch=count(skin_bad&seam),
                boundary_edges=[len(b[0]) for b in borders],shared_boundary_edges=len(np.intersect1d(borders[0][0],borders[1][0])),
                neutral_unmatched_edges=len(np.setxor1d(borders[0][0],borders[1][0])),base_nonmanifold_edges=[b[1] for b in borders])
    report['seams']['mouth_pairs']={name:len(a) for name,a,b in joined}
    if attached:
        allids=np.vstack([left[triangles[body]],lookup[tface]])
        open_e,nonmf,collapsed=edges(allids)
        a,b=allids.ravel().astype('u8'),np.roll(allids,-1,axis=1).ravel().astype('u8')
        dup=len(a)-len(np.unique((a<<32)+b))
        report['seams'].update(body_skin_mouth_open=len(open_e),nonmanifold=nonmf,collapsed=collapsed,
                               repeated_directed_edges=dup)
        if len(open_e) or nonmf or collapsed or dup:focus.append(dict(reason='combined_skin_topology',count=len(open_e)+nonmf+collapsed+dup))
    if report['seams']['skin_mismatch']:issues.append('Shared skin weights')
    for number,name in enumerate(m.names):
        deltas=[]
        rec=report['keys'][name]=dict(parts={},max_mm=0.)
        expected={q['primitive']:q for q in meta['keys'][name]}
        for i,part in enumerate(m.parts):
            target=part['targets'][number]
            p=positions[i];t=triangles[i]
            d=m.read(target['POSITION']).astype(float)*1000 if 'POSITION' in target else np.zeros_like(p)
            require(p.shape==d.shape and np.isfinite(d).all(),'Invalid delta '+name)
            changed=(d!=0).any(1)
            amount=mag(d)
            if expected[i]['moved']!=count(changed) or abs(expected[i]['max_mm']-peak(amount))>1.e-4:
                issues.append(name+' primitive '+str(i)+' metadata mismatch')
            rec['max_mm']=max(rec['max_mm'],peak(amount))
            deltas.append(d)
            if not changed.any():continue
            ids=np.flatnonzero(changed[t].any(1))
            names,group=regions[i]
            for code,label in enumerate(names):
                affected=ids[group[ids]==code]
                if not len(affected):continue
                z=geometry_change(p,d,t,affected)
                rec['parts'][label]=z
                q=np.unique(t[affected])
                z.update(moved_vertices=count(changed[q]),max_mm=peak(amount[q]),moved_bounds_mm=box(p[q][changed[q]]))
                if z['new_zero'] or z['new_zero_float32'] or z['dual_reversal'] or z['reversal_at_below_1pct']:
                    focus.append(dict(key=name,region=label,reason='geometry',dual=z['dual_reversal'],near_zero=z['reversal_at_below_1pct'],
                                  projected=z['front_reverse'],collapse=z['new_zero'],float32_collapse=z['new_zero_float32']))
        if joined:
            rec['oral_seam_gap_mm']={label:peak(mag(deltas[face][a]-deltas[face][b])) for label,a,b in joined}
            if any(z>1.e-6 for z in rec['oral_seam_gap_mm'].values()):issues.append(name+' oral seam')
        delta=np.vstack([deltas[i][q] for i,q in zip((body,face),idx)])
        gap=mag(delta-delta[reps[inv]])
        rec.update(seam_gap_mm=peak(gap[seam]),seam_splits=count((gap>1e-6)&seam),
                   duplicate_gap_mm=peak(gap[~seam]),duplicate_splits=count((gap>1e-6)&~seam))
        if rec['seam_splits']:issues.append(name+' body/face seam')
        if rec['duplicate_splits']:focus.append(dict(key=name,reason='non-seam duplicates diverge',max_mm=rec['duplicate_gap_mm']))
    report.update(integrity_pass=not issues,requires_geometry_review=bool(focus),
       max_seam_gap_mm=max((q['seam_gap_mm'] for q in report['keys'].values()),default=0.),
       neutral_zero_total=sum(q['zero'] for q in report['neutral'].values()),
       new_zero_per_key={name:sum(q['new_zero'] for q in r['parts'].values()) for name,r in report['keys'].items()})
    return report

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--input',type=Path,required=True)
    p.add_argument('--out',type=Path,required=True)
    p.add_argument('--shapes',type=Path)
    a=p.parse_args()
    meta=a.shapes or a.input.with_name('shapes.json')
    dst=a.out if a.out.suffix.lower()=='.json' else a.out/'shape_qa.json'
    require(dst.resolve()!=meta.resolve(),'Refusing to overwrite shapes.json')
    report=inspect(Model(a.input),json.loads(meta.read_bytes()))
    dst.parent.mkdir(parents=True,exist_ok=True)
    dst.write_text(json.dumps(report,indent=2,ensure_ascii=False,allow_nan=False),encoding='utf8')
    print('Integrity',report['integrity_pass'],report['issues'],'review items',len(report['review']),dst)
    print('Seams',report['seams'])
    for item in report['review']:print(item)
    if report['issues']:raise SystemExit(1)
if __name__=='__main__':main()



