"""UE Editor importer. Run with UnrealEditor-Cmd -run=pythonscript on the standalone sample."""
from pathlib import Path
import unreal as u
import json
home=Path(__file__).resolve().parents[1]
src=home/'ueinputs'
path='/Game/Aoi/Materials'
tools=u.AssetToolsHelpers.get_asset_tools()
lib=u.EditorAssetLibrary
edit=u.MaterialEditingLibrary
lib.make_directory(path)
def setp(obj,**pairs):
    for name,value in pairs.items():obj.set_editor_property(name,value)
    return obj

textures={key:lib.load_asset(path+'/'+key) for key in ['T_Eyes','T_Skin','T_Body']}
def inject(m,face,as_function=False):
    def expr(kind,x,y,**kw):
        return setp((edit.create_material_expression_in_function if as_function else edit.create_material_expression)(m,getattr(u,'MaterialExpression'+kind),x,y),**kw)
    def link(a,b,key='',output=''):
        if not edit.connect_material_expressions(a,output,b,key):raise RuntimeError('Missing input '+key+' from '+str(a)+' to '+str(b))
    def code(desc,body,ins,x,y):
        args=[setp(u.CustomInput(),input_name=k) for k in ins]
        obj=expr('Custom',x,y,description=desc,code=body,inputs=args,output_type=u.CustomMaterialOutputType.CMOT_FLOAT3)
        for key,value in ins.items():link(value,obj,key)
        return obj
    def param(key,group,x,y,vec=False):
        item=expr('VectorParameter' if vec else 'ScalarParameter',x,y,parameter_name=key,group=group)
        if not vec:setp(item,default_value=0.,slider_min=-1. if key in ['Smile','Tilt'] else 0.,slider_max=1.)
        else:setp(item,default_value=u.LinearColor(0,0,0,0))
        return item
    linear=u.MaterialSamplerType.SAMPLERTYPE_LINEAR_COLOR
    uv=expr('TextureCoordinate',-2170,-860,coordinate_index=1 if face else 0)
    skin=expr('TextureSample',-1760,-1030,texture=textures['T_Skin' if face else 'T_Body'],sampler_type=linear)
    link(uv,skin,'UVs')
    if face:
        eyes={'UV':uv,'Skin':skin}
        for i,k in enumerate(['Gaze','Blink','Brow','Tilt','Happy']):
            eyes[k]=param(k,'01 Eyes',-1690,-650+i*260,i<3)
        eyes['EyeAtlas']=expr('TextureObject',-1690,720,texture=textures['T_Eyes'],sampler_type=linear)
        # Tilt the aperture, lashes and creases, leaving the circular iris undeformed.
        eye_shader=(src/'eyes.hlsl').read_text(encoding='utf8')
        assert 'float3 rgb = skin;' in eye_shader and 'px - delta*px_scale' in eye_shader
        eye_shader=eye_shader.replace('float3 rgb = skin;', """float3 rgb = skin;
    float2 pupil_base = px;
    float warp = height_px * clamp(tilt,-1.,1.) * (.42 * (saturate(u)-.47)) * (1.-.6*b);
    p.y -= warp;
    px.y -= warp*px_scale.y;""").replace('px - delta*px_scale','pupil_base - delta*px_scale').replace('px-shift*px_scale','pupil_base-shift*px_scale')
        # The open-lid crease must vanish entirely before the lids touch.
        assert 'crease*(1.0-0.75*b)' in eye_shader
        eye_shader=eye_shader.replace('crease*(1.0-0.75*b)','crease*(1.0-smoothstep(.05,.82,b))')
        painted=code('01   Eyes / brows',eye_shader,eyes,-1200,-520)
        mouth={'UV':uv,'Skin':painted}
        for i,k in enumerate(['Jaw','Smile','AIU','E','O']):
            mouth[k]=param('Vowel'+k if k in ['E','O'] else k,'02 Mouth',-1140,-120+i*245,k=='AIU')
        color=code('02   Vowels / expression',(src/'mouth.hlsl').read_text(encoding='utf8'),mouth,-730,-510)
    else:color=skin
    return color,uv,expr,code
