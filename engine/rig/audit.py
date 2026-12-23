"""Compare exact seam/skin attributes and unlit neutral appearance before and after simplification.

Run with the project Python environment containing numpy, cv2 and moderngl.
"""
from pathlib import Path
import sys,json,hashlib
import numpy as np
import cv2
import moderngl as mg
sys.dont_write_bytecode=True
from build import Model
HERE=Path(__file__).resolve().parent
FOLDER=Path(sys.argv[1]).resolve() if len(sys.argv)>1 else Path('rig').resolve()
SRC=FOLDER.parent/'texture'/'Aoi.glb'

def geometry(m):
    # This exact-coordinate remap is solely for measurement. UV seams and
    # normal wedges in the actual game file are not merged.
    pos=np.vstack([m.vertices(i,"POSITION") for i in (0,1)])
    v,remap=np.unique(pos.view(np.dtype((np.void, 12))).ravel(),return_inverse=True)
    remap=remap.ravel()
    n=len(m.vertices(0,"POSITION"))
    tri=[r[m.triangles(i)] for i,r in enumerate((remap[:n],remap[n:]))]
    borders=[]
    for t in tri:
        a=t.ravel().astype("i8")
        b=np.roll(t,-1,axis=1).ravel()
        edges,count=np.unique(np.minimum(a,b)*len(v)+np.maximum(a,b),return_counts=True)
        assert count.max()<=2 and np.all(a!=b)
        borders.append(edges[count==1])
    assert np.array_equal(*borders)
    all_t=np.vstack(tri)
    assert len(np.unique(np.sort(all_t,axis=1),axis=0))==len(all_t)
    e0=v[borders[0]//len(v)];e1=v[borders[0]%len(v)]
    keys=sorted(bytes(a)+bytes(b) for a,b in zip(e0,e1))
    seam=hashlib.sha256(b''.join(keys)).hexdigest()
    if "skins" in m.g:
        skin=np.hstack([np.vstack([m.vertices(i,kind) for i in (0,1)]) for kind in ('JOINTS_0','WEIGHTS_0')])
        order=np.argsort(remap)
        eq=np.flatnonzero(np.diff(remap[order])==0)
        assert np.array_equal(skin[order[eq]],skin[order[eq+1]])
    return dict(boundary_edges=len(keys),boundary_sha256=seam,duplicate_faces=0,nonmanifold_edges=0,
                seam_skin_equal=True if "skins" in m.g else None)

def renderer(ctx,m):
    pr=ctx.program(vertex_shader="""#version 330
    in vec3 pos;in vec2 coord;out vec2 uv;
    uniform vec3 center;uniform float yaw;uniform vec2 scale;
    void main(){vec3 p=pos-center;
      p.xz=mat2(cos(yaw),sin(yaw),-sin(yaw),cos(yaw))*p.xz;
      gl_Position=vec4(p.xy*scale,-p.z,1.);uv=coord;}""",
      fragment_shader="""#version 330
      in vec2 uv;uniform sampler2D tex;out vec4 color;
      void main(){color=vec4(texture(tex,uv).rgb,1.);}""")
    draws=[]
    for i,part in enumerate(m.prims):
        mat=m.g['materials'][part['material']]
        base=mat['pbrMetallicRoughness']['baseColorTexture']
        assert base.get('texCoord',0)==i
        tex=m.g['textures'][base['index']]
        img=m.g['images'][tex['source']]
        raw=m.view(img['bufferView'])
        im=cv2.imdecode(np.frombuffer(raw,'u1'),cv2.IMREAD_COLOR)
        texture=ctx.texture(im.shape[1::-1],3,im)
        texture.filter=mg.LINEAR,mg.LINEAR
        texture.repeat_x=texture.repeat_y=(i==0)
        buffer=ctx.buffer(np.column_stack([m.vertices(i,'POSITION'),m.vertices(i,'TEXCOORD_'+str(i))]).astype('f4'))
        indices=ctx.buffer(m.triangles(i).astype('u4'))
        vao=ctx.vertex_array(pr,[(buffer,'3f 2f','pos','coord')],indices)
        draws.append((texture,vao))
    def draw(width,height,span,center,yaw):
        frame=ctx.simple_framebuffer((width,height),components=4)
        frame.use();frame.clear(.90,.90,.90,0)
        ctx.enable_only(mg.DEPTH_TEST|mg.CULL_FACE)
        pr['scale'].value=(2./span*height/width,2./span)
        pr['center'].value=tuple(center)
        pr['yaw'].value=np.radians(yaw)
        for texture,vao in draws:
            texture.use(0)
            vao.render()
        a=np.frombuffer(frame.read(components=4),'u1').reshape(height,width,4)[::-1].copy()
        frame.release()
        return a
    return draw

def main():
    src=Model(SRC);dst=Model(FOLDER/'Aoi.glb')
    checks=dict(source=geometry(src),game=geometry(dst))
    assert checks['source']['boundary_sha256']==checks['game']['boundary_sha256']
    for i in (0,1):
        for f in ('baseColorTexture','metallicRoughnessTexture','normalTexture'):
            def image(m):
                mat=m.g['materials'][m.prims[i]['material']]
                block=mat.get(f) or mat['pbrMetallicRoughness'].get(f)
                if block is not None:
                    t=m.g['textures'][block['index']]
                    return hashlib.sha256(m.view(m.g['images'][t['source']]['bufferView'])).hexdigest()
            assert image(src)==image(dst)
    ctx=mg.create_standalone_context(require=330)
    orig,game=renderer(ctx,src),renderer(ctx,dst)
    images=[]
    for which in ('full','face'):
        if which=='full':v=src.vertices(0,'POSITION')
        else:v=src.vertices(1,'POSITION')[np.unique(src.triangles(1))]
        c=(v.min(0)+v.max(0))*.5
        span=np.ptp(v[:,1])*(1.055 if which=='full' else 1.48)
        width,height=(1024,2048) if which=='full' else (1024,1024)
        output=[]
        for yaw in [0,45,-45,90]:
            a,b=[fn(width,height,span,c,yaw) for fn in (orig,game)]
            inside=(a[:,:,3]>0)&(b[:,:,3]>0)
            union=(a[:,:,3]>0)|(b[:,:,3]>0)
            error=cv2.absdiff(a[:,:,:3],b[:,:,:3])
            diff=error[inside].astype(float)
            checks[which+str(yaw)]=dict(silhouette_iou=float(inside.sum()/union.sum()),
                srgb_mae=float(diff.mean()),p95=float(np.percentile(diff,95)),p99=float(np.percentile(diff,99)))
            if yaw in (0,45):
                pair=np.hstack([a[:,:,:3],b[:,:,:3]])
                output.append(cv2.resize(pair,None,fx=.44,fy=.44,interpolation=cv2.INTER_AREA))
        images.append(np.hstack(output))
    assert cv2.imwrite(str(FOLDER/'mesh-review.png'),np.vstack(images))
    (FOLDER/'audit.json').write_text(json.dumps(checks,indent=2),encoding='utf8')
    print(checks)

if __name__=='__main__':main()
