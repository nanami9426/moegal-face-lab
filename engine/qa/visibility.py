"""Optional orthographic depth test in the mouth region. Requires ModernGL + NumPy."""
from pathlib import Path
import argparse,json,sys
import numpy as np
import moderngl as mg
sys.dont_write_bytecode=True
from inspect_shapes import Model,require,geometry,mag,dot

def inspect(m,meta,res):
    require(m.sha==meta['glb_sha256'],'Unexpected input hash')
    face=m.slots.index('AutoFace')
    parts={p['part']:p for p in meta['panels']}
    def panel_ids(name):
        p=parts[name]
        return np.arange(p['offset'],p['offset']+p['vertices'])
    positions=[m.attr(i,'POSITION').copy()*1000 for i in range(len(m.parts))]
    oral='OralCavity' in parts
    inner=panel_ids('LipRim' if oral else 'Cavity')
    xyz=positions[face][inner]
    center=(xyz.max(0)+xyz.min(0))*.5
    span=float(np.ptp(xyz[:,0])*1.8)
    require(span>0,'Invalid mouth')
    ctx=mg.create_standalone_context(require=330)
    fb=ctx.simple_framebuffer((res,res),components=4)
    program=ctx.program(vertex_shader="""#version 330
        in vec3 xyz;
        uniform vec3 center;
        uniform float scale;
        uniform float yaw;
        void main() {
            vec3 p=xyz-center;
            p.xz=mat2(cos(yaw),sin(yaw),-sin(yaw),cos(yaw))*p.xz;
            gl_Position=vec4(p.xy*scale,-p.z/500.,1.);
        }""",fragment_shader="""#version 330
        uniform float code;
        out vec4 color;
        uniform int base;
        void main(){
            int k=gl_PrimitiveID+base;
            color=vec4(code,float(k & 255)/255.,float((k>>8)&255)/255.,float((k>>16)&255)/255.);
        }""")
    program['center'].value=tuple(center)
    program['scale'].value=2./span
    names=['Empty']
    vbos=[];draw=[];first=1;source=[]
    for i,p in enumerate(m.parts):
        t=m.read(p['indices']).reshape(-1,3)
        base=m.slots[i]
        v=ctx.buffer(positions[i].astype('f4'))
        vbos.append(v)
        seg=np.zeros(len(t),'u1')
        names.append(base)
        default=len(names)-1
        seg.fill(default)
        if i==face:
            for name,z in parts.items():
                lo=z['offset'];hi=lo+z['vertices']
                own=((t>=lo)&(t<hi)).all(1)
                names.append(name)
                seg[own]=len(names)-1
        for code in np.unique(seg):
            idx=ctx.buffer(t[seg==code].astype('u4'))
            tr=t[seg==code]
            draw.append((int(code),ctx.vertex_array(program,[(v,'3f','xyz')],idx),first))
            if names[int(code)] in ('OralCavity','LipRim','PerioralSkin','Teeth','Tongue'):
                source.append((i,int(code),first,tr,geometry(positions[i].astype(float),tr)[2]))
            first+=len(tr)
    def render(angle):
        fb.use()
        fb.clear(0.,0.,0.,0.)
        ctx.enable_only(mg.CULL_FACE|mg.DEPTH_TEST)
        program['yaw'].value=np.deg2rad(angle)
        for k,vao,start in draw:
            program['base'].value=start
            program['code'].value=k/255.
            vao.render()
        raw=np.frombuffer(fb.read(components=4),'u1').reshape(res,res,4)
        ids=raw[:,:,0]
        triangles=raw[:,:,1].astype('u4')+(raw[:,:,2].astype('u4')<<8)+(raw[:,:,3].astype('u4')<<16)
        samples=np.bincount(triangles.ravel(),minlength=first)
        result={}
        for i,code,start,tr,c0 in source:
            pixels=samples[start:start+len(tr)]
            c1=geometry(current[i].astype(float),tr)[2]
            flipped=(dot(c0,c1)<0)&(c0[:,2]>.1*mag(c0))&(c1[:,2]<0)
            result[names[code]]=dict(reversed_count=int(flipped.sum()),visible_reversed_count=int(np.sum((pixels>0)&flipped)),
                 visible_reversed_mm2=round(float(pixels[flipped].sum()*(span/res)**2),6))
        report['reversed_at_end'][name][str(angle)]=result
        counts=np.bincount(ids.ravel(),minlength=len(names))
        return {k:round(float(counts[j]*(span/res)**2),6) for j,k in enumerate(names)
                if k in ('OralCavity','LipRim','Cavity','Tongue','Teeth','LipUpper','LipLower')}
    states={'Basis':{}}
    for name in m.names:
        if name.startswith('Viseme_') or name in ('JawOpen','TongueUp','Joy','Sad','Surprise','Angry'):
            states[name]={name:1.}
    if 'TongueUp' in m.names and 'JawOpen' in m.names:
        states['JawTongue']={'JawOpen':1.,'TongueUp':1.}
    views=[0,-45,45]
    report=dict(glb_sha256=m.sha,span_mm=span,center_mm=center.tolist(),resolution=res,
                pixel_mm2=(span/res)**2,angles_deg=views,states=states,visible_mm2={},reversed_at_end={})
    for name,keys in states.items():
        current=[];report['reversed_at_end'][name]={}
        for i,p in enumerate(m.parts):
            q=positions[i].copy()
            for k,w in keys.items():
                target=p['targets'][m.names.index(k)]
                if 'POSITION' in target:q+=m.read(target['POSITION'])*(w*1000)
            current.append(q)
            vbos[i].write(np.ascontiguousarray(q,dtype='f4').tobytes())
        values=report['visible_mm2'][name]={str(deg):render(deg) for deg in views}
        print(name,values['0'])
    return report

if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--input',required=True,type=Path)
    ap.add_argument('--out',required=True,type=Path)
    ap.add_argument('--size',type=int,default=960)
    a=ap.parse_args()
    a.out.mkdir(exist_ok=True,parents=True)
    result=inspect(Model(a.input),json.loads(a.input.with_name('shapes.json').read_bytes()),a.size)
    (a.out/'mouth_visibility.json').write_text(json.dumps(result,indent=2),encoding='utf8')


