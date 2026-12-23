"""Use D3D11 to run both UE nodes on the current T_Skin and T_Eyes."""
from PIL import Image
import ctypes as c

P = c.c_void_p
S = c.c_char_p
U = c.c_uint
compiler = c.WinDLL('d3dcompiler_47.dll').D3DCompile
compiler.argtypes = [S,c.c_size_t,S,P,P,S,S,U,U,c.POINTER(P),c.POINTER(P)]
compiler.restype = c.c_int32


def read(blob):
    if not blob: return b''
    table = c.cast(blob, c.POINTER(c.POINTER(P))).contents
    start = c.WINFUNCTYPE(P,P)(table[3])(blob)
    size = c.WINFUNCTYPE(c.c_size_t,P)(table[4])(blob)
    data = c.string_at(start,size)
    c.WINFUNCTYPE(U,P)(table[2])(blob)
    return data


P, U, H, F = c.c_void_p, c.c_uint, c.c_int32, c.c_float
ref = c.byref


class Mapping(c.Structure):
    _fields_ = [('data',P), ('pitch',U), ('depth',U)]


def check(hr):
    if hr < 0:
        raise RuntimeError(f'D3D11 HRESULT 0x{hr & 0xffffffff:08x}')


def call(obj, index, result, types, *args):
    # ID3D11Device/ID3D11DeviceContext COM methods in Windows SDK d3d11.h order.
    table = c.cast(obj, c.POINTER(c.POINTER(P))).contents
    return c.WINFUNCTYPE(result, P, *types)(table[index])(obj,*args)


def bytecode(text, profile):
    code, errors = P(), P()
    source = text.encode('utf-8')
    status = compiler(source,len(source),b'Eyes.hlsl',None,None,b'main',profile,1<<11,0,ref(code),ref(errors))
    log = read(errors).decode('utf8',errors='replace').rstrip('\0')
    if status < 0:
        raise RuntimeError(log)
    return read(code)


VS = """
float4 main(uint id : SV_VertexID) : SV_Position {
    float2 q=float2((id<<1)&2, id&2);
    return float4(q * float2(2.,-2.)+float2(-1.,1.),0.,1.);
}
"""

PS = """
Texture2D Tex : register(t0);
Texture2D SkinMap : register(t1);
SamplerState TexSampler : register(s0);
cbuffer Pose : register(b0) {
    float4 gaze_blink; float4 brow_tilt_happy; float4 mouth_ctl; float4 aiue; float4 uv_range;
}
float3 Eyes(float2 UV, float3 Skin, float2 Gaze, float2 Blink, float2 Brow, float Tilt,
            float Happy, Texture2D EyeAtlas, SamplerState EyeAtlasSampler) {
    @@eye@@
}
float3 Mouth(float2 UV, float3 Skin, float Jaw, float Smile, float3 AIU, float E, float O) {
    @@mouth@@
}
float4 main(float4 frag : SV_Position) : SV_Target {
    float2 uv = uv_range.xy + frag.xy * uv_range.zw;
    float3 skin = SkinMap.SampleLevel(TexSampler,uv,0.0).rgb;
    float3 eyes = Eyes(uv,skin,gaze_blink.xy,gaze_blink.zw,brow_tilt_happy.xy,
                       brow_tilt_happy.z,brow_tilt_happy.w,Tex,TexSampler);
    float3 rgb = Mouth(uv,eyes,mouth_ctl.x,mouth_ctl.y,aiue.xyz,aiue.w,mouth_ctl.z);
    return float4(rgb,1.0);
}
"""


class Device:
    def __init__(self, folder):
        self.dev, self.ctx, level = P(), P(), U()
        f = c.WinDLL('d3d11.dll').D3D11CreateDevice
        f.argtypes = [P,U,P,U,P,U,U,P,P,P]
        f.restype = H
        result=f(None,1,None,0,None,0,7,ref(self.dev),ref(level),ref(self.ctx))
        self.driver='D3D11 hardware'
        if result < 0:
            self.driver='D3D11 WARP'
            check(f(None,5,None,0,None,0,7,ref(self.dev),ref(level),ref(self.ctx)))
        self.level = f'0x{level.value:04x}'
        self.objects = [self.dev,self.ctx]
        vs = bytecode(VS,b'vs_5_0')
        eye=(folder/'eyes.hlsl').read_text('utf8')
        mouth=(folder/'mouth.hlsl').read_text('utf8')
        ps = bytecode(PS.replace('@@eye@@',eye).replace('@@mouth@@',mouth),b'ps_5_0')
        for blob, create, bind in ((vs,12,11),(ps,15,9)):
            shader = self.create(create,[P,c.c_size_t,P],blob,len(blob),None)
            self.bind(bind,[P,P,U],shader,None,0)
        self.bind(24,[U],4)  # triangle list
        self.params = self.create(3,[P,P],(U*6)(80,0,4,0,0,0),None)
        self.bind(16,[U,U,P],0,1,ref(self.params))
        # Texture2D RGBA8_UNORM, RTV + SRV + GENERATE_MIPS.
        image = Image.open(folder/'T_Eyes.png').convert('RGBA')
        tex = self.create(5,[P,P],(U*11)(*image.size,0,1,28,1,0,0,40,0,1),None)
        self.bind(48,[P,U,P,P,U,U],tex,0,None,image.tobytes(),4*image.width,0)
        view = self.create(7,[P,P],tex,None)
        self.bind(54,[P],view)
        self.bind(8,[U,U,P],0,1,ref(view))
        image = Image.open(folder/'T_Skin.png').convert('RGBA')
        self.canvas=image.size
        tex = self.create(5,[P,P],(U*11)(*image.size,1,1,28,1,0,0,8,0,0),None)
        self.bind(48,[P,U,P,P,U,U],tex,0,None,image.tobytes(),4*image.width,0)
        view = self.create(7,[P,P],tex,None)
        self.bind(8,[U,U,P],1,1,ref(view))
        spec = (U*13)(0x15,3,3,3,0,1,1,0,0,0,0,0,0x7f7fffff)
        sampler = self.create(23,[P],spec)
        self.bind(10,[U,U,P],0,1,ref(sampler))

    def create(self, idx, types, *args):
        instance = P()
        check(call(self.dev,idx,H,types+[P],*args,ref(instance)))
        self.objects.append(instance)
        return instance

    def bind(self, idx, types, *args):
        call(self.ctx,idx,None,types,*args)

    def target(self,w,h):
        self.w, self.h = w,h
        self.screen=self.create(5,[P,P],(U*11)(w,h,1,1,28,1,0,0,32,0,0),None)
        self.stage=self.create(5,[P,P],(U*11)(w,h,1,1,28,1,0,3,0,0x20000,0),None)
        rtv = self.create(9,[P,P],self.screen,None)
        self.bind(33,[U,P,P],1,ref(rtv),None)
        self.bind(44,[U,P],1,(F*6)(0,0,w,h,0,1))

    def render(self, region, *, gaze=(0,0), blink=(0,0), brow=(0,0), tilt=0, happy=0,
               jaw=0, smile=0, vowels=(0,0,0,0,0)):
        x,y,width,height=region
        cw,ch=self.canvas
        constants = (F*20)(*gaze,*blink,*brow,tilt,happy,jaw,smile,vowels[4],0,*vowels[:4],
                           x/cw,y/ch,width/self.w/cw,height/self.h/ch)
        self.bind(48,[P,U,P,P,U,U],self.params,0,None,constants,0,0)
        self.bind(13,[U,U],3,0)
        self.bind(47,[P,P],self.stage,self.screen)
        mapping=Mapping()
        check(call(self.ctx,14,H,[P,U,U,U,P],self.stage,0,1,0,ref(mapping)))
        pixels=c.string_at(mapping.data,mapping.pitch*self.h)
        self.bind(15,[P,U],self.stage,0)
        return Image.frombytes('RGBA',(self.w,self.h),pixels,'raw','RGBA',mapping.pitch,1).convert('RGB')

    def close(self):
        self.bind(110,[])
        for obj in reversed(self.objects):
            call(obj,2,U,[])


