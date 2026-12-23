"""Keep the character's neutral material slot. All expression controls live on the mesh."""
from pathlib import Path
import unreal as u
lib=u.EditorAssetLibrary
edit=u.MaterialEditingLibrary
face=lib.load_asset('/Game/Aoi/Materials/M_AoiFace')
assert face
folder='/Game/Aoi/Presets'
lib.make_directory(folder)
name='MI_Neutral'
target=folder+'/'+name
inst=lib.load_asset(target) if lib.does_asset_exist(target) else u.AssetToolsHelpers.get_asset_tools().create_asset(
    name,folder,u.MaterialInstanceConstant,u.MaterialInstanceConstantFactoryNew())
edit.set_material_instance_parent(inst,face)
edit.clear_all_material_instance_parameters(inst)
edit.update_material_instance(inst)
lib.save_loaded_asset(inst,False)
u.log('AOI_MATERIALS_DONE')

