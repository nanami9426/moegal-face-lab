"""Visibility of third-band faces from corners.py. Requires ModernGL and NumPy."""
from corners import Model, np, Path, argparse, json, require, ranges,strict
import moderngl as mg

def probe(path,report,res):
    src=path/'Aoi.glb' if path.is_dir() else path
    meta=json.loads(src.with_name('shapes.json').read_bytes())
    m=Model(src)
    require(m.sha==meta['glb_sha256']==report['sha256'],'mismatched GLB or report')
    j=m.slots.index('AutoFace')
    lip=next(p for p in meta['panels'] if p['part']=='LipRim')
    v=m.attr(j,'POSITION')[lip['offset']:lip['offset']+lip['vertices']]*1000
    center=(v.min(0)+v.max(0))*.5
    span=float(np.ptp(v[:,0])*1.8)
    ctx=mg.create_standalone_context(require=330)
    fb=ctx.simple_framebuffer((res,res),components=1)
    fb.use()
    ctx.enable_only(mg.DEPTH_TEST|mg.CULL_FACE)
    prog=ctx.program(vertex_shader="""#version 330
    in vec3 origin; in vec3 shift;
    uniform float weight; uniform vec3 center; uniform float yaw; uniform float scale;
    void main(){
      vec3 p=origin+weight*shift-center;
      p.xz=mat2(cos(yaw),sin(yaw),-sin(yaw),cos(yaw))*p.xz;
      gl_Position=vec4(p.xy*scale,-p.z/500.,1.);
    }""",fragment_shader="""#version 330
    uniform int focus;
    out vec4 color;
    void main(){
      float code=gl_PrimitiveID>=focus?float(gl_PrimitiveID-focus+1)/255.:0.;
      color=vec4(code,0.,0.,1.);
    }""")
    prog['center'].value=tuple(center)
    prog['scale'].value=2/span
    vertices=[];indices=[];offs=0
    for i,part in enumerate(m.parts):
        x=m.attr(i,'POSITION')*1000
        vertices.append(x)
        indices.append(m.read(part['indices']).reshape(-1,3).astype('i8')+offs)
        offs+=len(x)
    p=np.concatenate(vertices)
    tri=np.vstack(indices)
    foffset=sum(len(idx) for idx in indices[:j])
    teeth=next(part for part in meta['panels'] if part['part']=='Teeth')
    voxel_start=sum(len(v) for v in vertices[:j])+teeth['offset']
    tooth_tri=indices[j][(indices[j].min(axis=1)>=voxel_start)&(indices[j].max(axis=1)<voxel_start+teeth['vertices'])]
    report_out=dict(sha256=m.sha,resolution=res,pixel_mm2=(span/res)**2,span_mm=span,probes={})
    for pose,state in report['poses'].items():
        if not state['flagged_contacts']:continue
        flags=np.array([q['id'] for q in state['flags'] if q['band']=='ThirdBand'],dtype=int)
        if not len(flags):continue
        assert len(flags)<=254
        flagged=flags+foffset
        d=np.vstack([sum(g*m.read(part['targets'][m.names.index(k)]['POSITION']) for k,g in state['weights'].items()) for part in m.parts])*1000.
        # Vertical clipping cannot introduce additional occluders. The y-axis is fixed for all tested yaw.
        a=p[:,1]-center[1];b=a+d[:,1]
        ok=(np.minimum(a,b)[tri].min(1)<span*.501)&(np.maximum(a,b)[tri].max(1)>-span*.501)
        ok[flagged]=False
        ordered=np.r_[tri[ok],tri[flagged]]
        prog['focus'].value=int(ok.sum())
        coords=ctx.buffer(np.c_[p,d].astype('f4'))
        elements=ctx.buffer(ordered.astype('u4'))
        draw=ctx.vertex_array(prog,[(coords,'3f 3f','origin','shift')],elements)
        intervals=[(v['first'],v['last']) for v in state['flagged_contacts'].values()]
        active=[float(t) for t in np.linspace(0,1,report['steps']) if any(a-1e-7<=t<=b+1e-7 for a,b in intervals)]
        contacts={}
        for t in active:
            ta=p[tri[flagged]].astype(float)+t*d[tri[flagged]]
            tb=p[tooth_tri].astype(float)+t*d[tooth_tri]
            a,b=ranges(ta);c,e=ranges(tb)
            i,jj=np.where(((b[:,None]>=c[None])&(a[:,None]<=e[None])).all(2))
            hit=strict(ta[i],tb[jj])|strict(tb[jj],ta[i])
            contacts[f'{t:.5f}']=np.unique(flags[i[hit]]).tolist()
        views={}
        for angle in [0,-45,45,-65,65]:
            prog['yaw'].value=float(np.deg2rad(angle))
            observed={}
            for t in active:
                prog['weight'].value=t
                fb.clear(0.,0.,0.,0.,depth=1.)
                draw.render()
                raw=np.frombuffer(fb.read(components=1,alignment=1),dtype='u1')
                if raw.any():
                    h=np.bincount(raw,minlength=len(flags)+1)[1:]
                    observed[f'{t:.5f}']={int(k):int(n) for k,n in zip(flags,h) if n}
            peak=max((sum(hit.values()) for hit in observed.values()),default=0)
            current=max((sum(n for k,n in hit.items() if k in contacts[s]) for s,hit in observed.items()),default=0)
            views[str(angle)]=dict(peak_mm2=round(peak*(span/res)**2,6),crossing_face_peak_mm2=round(current*(span/res)**2,6),visible=observed)
        report_out['probes'][pose]=dict(samples=len(active),intervals=intervals,crossing_now=contacts,views=views)
        print(src.parent.name,pose,len(active),[v['crossing_face_peak_mm2'] for v in views.values()],flush=True)
        draw.release();elements.release();coords.release()
    ctx.release()
    return report_out

def main():
    cli=argparse.ArgumentParser()
    cli.add_argument('--input',type=Path,nargs='+',required=True)
    cli.add_argument('--out',type=Path,required=True)
    cli.add_argument('--size',type=int,default=720)
    args=cli.parse_args()
    for f in args.input:
        tag=f.name if f.is_dir() else f.parent.name
        rec=json.loads((args.out/(tag+'_corners.json')).read_bytes())
        result=probe(f,rec,args.size)
        (args.out/(tag+'_views.json')).write_text(json.dumps(result,indent=2),encoding='utf8')
if __name__=='__main__':main()
