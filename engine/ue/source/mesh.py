from pathlib import Path
import unreal as u,json
home=Path(__file__).resolve().parents[1]
lib=u.EditorAssetLibrary
def setp(obj,**pairs):
    for name,value in pairs.items():obj.set_editor_property(name,value)
    return obj
path='/Game/Aoi/Model'
lib.make_directory(path)
if not lib.does_asset_exist(path+'/SK_Aoi'):
    options=setp(u.FbxImportUI(),automated_import_should_detect_type=False,import_as_skeletal=True,
        import_mesh=True,import_materials=False,import_textures=False,import_animations=False,
        mesh_type_to_import=u.FBXImportType.FBXIT_SKELETAL_MESH,create_physics_asset=False)
    data=options.get_editor_property('skeletal_mesh_import_data')
    setp(data,convert_scene=True,convert_scene_unit=True,force_front_x_axis=False,
          import_morph_targets=False,import_mesh_lods=False,normal_import_method=u.FBXNormalImportMethod.FBXNIM_IMPORT_NORMALS)
    task=setp(u.AssetImportTask(),filename=str(home/'ueinputs/SK_Aoi.fbx'),destination_path=path,
         automated=True,save=True,replace_existing=False,options=options,factory=u.FbxFactory())
    u.AssetToolsHelpers.get_asset_tools().import_asset_tasks([task])
    u.log('AOI_IMPORT '+str(task.get_editor_property('imported_object_paths')))
mesh=lib.load_asset(path+'/SK_Aoi')
assert mesh
skel=mesh.get_editor_property('skeleton')
assert skel
u.log("AOI_SKELETON "+skel.get_path_name())
lib.save_loaded_asset(skel,False)
mats=list(mesh.get_editor_property('materials'))
u.log('AOI_SLOTS '+str([str(s.material_slot_name) for s in mats]))
assert len(mats)==2
for slot in mats:
    name=str(slot.material_slot_name)
    assert name in ['AutoFace','AutoBody']
    slot.material_interface=lib.load_asset('/Game/Aoi/Presets/MI_Neutral' if name=='AutoFace' else '/Game/Aoi/Materials/M_AoiBody')
    assert slot.material_interface
mesh.set_editor_property('materials',mats)
for slot in mesh.get_editor_property('materials'):
    assert slot.material_interface
lib.save_loaded_asset(mesh,False)
sub=u.get_editor_subsystem(u.SkeletalMeshEditorSubsystem)
settings=sub.get_lod_build_settings(mesh,0)
u.log("AOI_RECOMPUTE "+str(settings.get_editor_property("recompute_normals")))
assert not settings.get_editor_property("recompute_normals")
u.log('AOI_MESH_DONE '+str((sub.get_num_verts(mesh,0),sub.get_num_sections(mesh,0),mesh.get_bounds())))

