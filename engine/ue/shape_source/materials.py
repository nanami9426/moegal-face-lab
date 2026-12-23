"""Build the two static character materials from PNG colors."""
from pathlib import Path
import struct,sys
import unreal as u
home=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(home/'source'))
from paint import cel,mesh_usage,setp

src=home/'ueinputs'
path='/Game/Aoi/Materials'
tools=u.AssetToolsHelpers.get_asset_tools()
lib=u.EditorAssetLibrary
edit=u.MaterialEditingLibrary
lib.make_directory(path)

def texture(name):
    origin=src/(name+'.png')
    with origin.open('rb') as f:
        header=f.read(24)
    assert header.startswith(b'\x89PNG\r\n\x1a\n'),origin
    size=struct.unpack('>II',header[16:24])
    if name=='T_Skin':assert size==(4096,4096),size
    dest=path+'/'+name
    if not lib.does_asset_exist(dest):
        task=setp(u.AssetImportTask(),filename=str(origin),destination_path=path,automated=True,replace_existing=False,save=True)
        tools.import_asset_tasks([task])
    asset=lib.load_asset(dest)
    assert asset
    setp(asset,compression_settings=u.TextureCompressionSettings.TC_EDITOR_ICON,
          never_stream=True,virtual_texture_streaming=False,filter=u.TextureFilter.TF_TRILINEAR,srgb=True)
    assert asset.get_editor_property('srgb')
    lib.save_loaded_asset(asset,False)
    u.log('AOI_ATLAS '+name+' size='+str(size)+' sRGB=True')
    return asset

def material(name,face):
    dst=path+'/'+name
    m=lib.load_asset(dst) if lib.does_asset_exist(dst) else tools.create_asset(name,path,u.Material,u.MaterialFactoryNew())
    edit.delete_all_material_expressions(m)
    setp(m,shading_model=u.MaterialShadingModel.MSM_UNLIT,two_sided=False)
    mesh_usage(m)
    color=cel(m,face)
    assert edit.connect_material_property(color,'',u.MaterialProperty.MP_EMISSIVE_COLOR)
    edit.recompile_material(m)
    lib.save_loaded_asset(m,False)
    u.log('AOI_MATERIAL '+name+' static RGB')
    return m

for name in ['T_Body','T_Skin']:texture(name)
material('M_AoiBody',False)
material('M_AoiFace',True)

