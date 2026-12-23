"""Tripo textured single-mesh reader and orthographic probe. glTF axes +Y up, +Z towards camera."""
from pathlib import Path
from pygltflib import GLTF2
import numpy as np,cv2,moderngl as mg, json
def dump(path,data):
    Path(path).write_text(json.dumps(data,indent=2,ensure_ascii=False,allow_nan=False,default=lambda a:a.tolist()),encoding='utf-8')
def read(p):return json.loads(Path(p).read_text(encoding='utf-8'))
def view(frame):
    return np.array(frame['center']),frame['span'],frame['size']
def xy(p,frame):
    c,w,n=view(frame)
    return (p[...,:2]-c)*[n/w,-n/w]+(n-1)/2
def world(p,frame):
    c,w,n=view(frame)
    return (p[...,:2]-(n-1)/2)*[w/n,-w/n]+c
def save(path,a):
    assert cv2.imwrite(str(path),a)
class Scene:
    def __init__(self,path):
        self.asset=g=GLTF2.load_binary(str(path))
        if len(g.nodes)!=1 or g.nodes[0].mesh!=0 or len(g.meshes[0].primitives)!=1: raise ValueError('Expected one Tripo mesh/primitive')
        node=g.nodes[0]
        if node.matrix or node.translation or node.rotation or node.scale:raise ValueError('Expected baked transforms')
        self.bin=blob=g.binary_blob()
        def data(i):
            v=g.bufferViews[i]
            return memoryview(blob)[v.byteOffset or 0:(v.byteOffset or 0)+v.byteLength]
        def att(i):
            a=g.accessors[i]
            assert not g.bufferViews[a.bufferView].byteStride and a.sparse is None
            return np.frombuffer(data(a.bufferView),{5126:'<f4',5125:'<u4',5123:'<u2'}[a.componentType],offset=a.byteOffset or 0).reshape(a.count,-1)
        p=g.meshes[0].primitives[0]
        assert p.mode in (None,4)
        self.pos=att(p.attributes.POSITION)
        self.uv=att(p.attributes.TEXCOORD_0)
        self.tri=att(p.indices).reshape(-1,3).astype('u4',copy=False)
        mat=g.materials[p.material].pbrMetallicRoughness
        assert mat.baseColorTexture.texCoord in (None,0)
        self.image_index=g.textures[mat.baseColorTexture.index].source
        self.tex=cv2.imdecode(np.frombuffer(data(g.images[self.image_index].bufferView),'u1'),cv2.IMREAD_COLOR)
        self.h,self.w=self.tex.shape[:2]
        v0,v1=self.pos.min(0),self.pos.max(0)
        side=float(v1[1]-v0[1])*.5
        self.upper=dict(center=[float((v1[0]+v0[0])/2),float(v1[1]-.44*side)],span=side,size=1536)
        self.ctx=ctx=mg.create_standalone_context(require=330)
        self.span=float(np.abs(self.pos).max())*2
        self.buf=ctx.buffer(np.column_stack([self.pos,self.uv]).astype('f4'))
        self.ibo=ctx.buffer(self.tri)
    def render(self,f,texture=None,angle=0,nearest=False):
        ctx=self.ctx
        pr=ctx.program(vertex_shader="""#version 330
        uniform vec3 pivot; uniform vec2 scale; uniform float yaw;
        in vec3 pos; in vec2 st; out vec2 uv;
        void main(){ vec3 r=pos-pivot;
        r.xz=mat2(cos(yaw),sin(yaw),-sin(yaw),cos(yaw))*r.xz;
        gl_Position=vec4(r.xy*scale.x,-r.z*scale.y,1.); uv=st; }""",
        fragment_shader="""#version 330
        in vec2 uv;
        uniform sampler2D tex;
        layout(location=0) out vec4 color;
        layout(location=1) out vec4 info;
        void main(){color=texture(tex,uv);info=vec4(uv,gl_FragCoord.z,float(gl_PrimitiveID+1));}""")
        c,w,n=view(f)
        pr['pivot'].value=(*c,f.get('pivotZ',0.))
        pr['scale'].value=(2/w,1/self.span)
        pr['yaw'].value=np.radians(angle)
        im=self.tex if texture is None else texture
        tex=ctx.texture(im.shape[1::-1],im.shape[2],np.ascontiguousarray(im))
        if nearest:tex.filter=(mg.NEAREST,mg.NEAREST)
        tex.use()
        a=ctx.texture((n,n),4);b=ctx.texture((n,n),4,dtype='f4')
        d=ctx.depth_renderbuffer((n,n))
        fb=ctx.framebuffer([a,b],d);fb.use()
        fb.clear()
        ctx.enable_only(mg.DEPTH_TEST|mg.CULL_FACE)
        vao=ctx.vertex_array(pr,[(self.buf,'3f 2f','pos','st')],self.ibo)
        vao.render()
        out=np.frombuffer(a.read(),np.uint8).reshape(n,n,4)[::-1,:,:3].copy()
        info=np.frombuffer(b.read(),'f4').reshape(n,n,4)[::-1].copy()
        info[:,:,2]=(1-2*info[:,:,2])*self.span+f.get('pivotZ',0)
        info[:,:,3]-=1
        out[info[:,:,3]<0]=238
        for item in (vao,tex,pr,fb,d,a,b):item.release()
        return out,info
    def initial(self,out):
        im,_=self.render(self.upper)
        save(out/'front.png',im);dump(out/'upper.json',self.upper)
        print('Input',len(self.pos),len(self.tri),self.w,self.h,self.ctx.info['GL_RENDERER'])
if __name__=='__main__':
    import sys
    s=Scene(sys.argv[1]);s.initial(Path(sys.argv[2]))
