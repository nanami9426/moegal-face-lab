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

def texture(name):
    dest=path+'/'+name
    if not lib.does_asset_exist(dest):
        task=setp(u.AssetImportTask(),filename=str(src/(name+'.png')),destination_path=path,automated=True,replace_existing=False,save=True)
        tools.import_asset_tasks([task])
    asset=lib.load_asset(dest)
    assert asset
    setp(asset,srgb=False,compression_settings=u.TextureCompressionSettings.TC_EDITOR_ICON,
          never_stream=True,virtual_texture_streaming=False,filter=u.TextureFilter.TF_TRILINEAR)
    if name=='T_Eyes':setp(asset,compression_no_alpha=False)
    lib.save_loaded_asset(asset,False)
    return asset
textures={key:texture(key) for key in ['T_Eyes','T_Skin','T_Body']}
def material(name,face):
    dst=path+'/'+name
    m=lib.load_asset(dst) if lib.does_asset_exist(dst) else tools.create_asset(name,path,u.Material,u.MaterialFactoryNew())
    edit.delete_all_material_expressions(m)
    setp(m,shading_model=u.MaterialShadingModel.MSM_UNLIT,two_sided=False)
    edit.set_base_material_usage(m,u.MaterialUsage.MATUSAGE_SKELETAL_MESH)
    import sys
    sys.path.insert(0,str(home/'source'))
    from paint import inject
    color,uv,expr,code=inject(m,face)
    normal=expr('PixelNormalWS',-740,-800)
    cel='float v = smoothstep(-0.70, -0.15, N.z); '
    if face:
        # Do not light the baked resting eyelids and lip groove during a blink or speech.
        # Recover the three local regions from the generated inputs, in UV1.
        import re
        info=json.loads((src/'eyes.json').read_text(encoding='utf8'))
        mouth_text=(src/'mouth.hlsl').read_text(encoding='utf8')
        frame,mx,my=map(float,re.search(r'UV \* ([.0-9]+) - float2\(([.0-9]+), ([.0-9]+)\)',mouth_text).groups())
        width=float(re.search(r'float span_m = ([.0-9]+)',mouth_text).group(1))
        regions=[(mx/frame,my/frame,.82*width/frame,.54*width/frame)]
        cw,ch=info['canvas_px']
        for side in ('R','L'):
            x,y,w,h=info['crops'][side+'_white']
            regions.append(((x+.5*w)/cw,(y+.28*h)/ch,.93*w/cw,1.37*h/ch))
        cel+='float mask = 0.; '
        for x,y,w,h in regions:
            cel+=f'mask=max(mask,1.-smoothstep(.72,1.,length((Tex.xy-float2({x:.8f},{y:.8f}))/float2({w:.8f},{h:.8f})))); '
        cel+='v=lerp(v,1.,mask); '
    finish=code('03   Warm cel tone',cel+'return pow(saturate(Ink.rgb), 2.2) * lerp(float3(.875,.846,.861),float3(1.,1.,1.),v);',dict(Ink=color,N=normal,Tex=uv),-330,-500)
    assert edit.connect_material_property(finish,'',u.MaterialProperty.MP_EMISSIVE_COLOR)
    edit.recompile_material(m)
    lib.save_loaded_asset(m,False)
    u.log('AOI_MATERIAL '+name+' '+str(edit.get_scalar_parameter_names(m))+' '+str(edit.get_vector_parameter_names(m)))
    return m
body=material('M_AoiBody',False)
face=material('M_AoiFace',True)
