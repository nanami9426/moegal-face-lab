import unreal as u
lib=u.EditorAssetLibrary
edit=u.MaterialEditingLibrary
mesh=lib.load_asset('/Game/Aoi/Model/SK_Aoi')
for mat in mesh.get_editor_property('materials'):
    u.log('AOI_SLOT '+str(mat.material_slot_name)+' '+str(mat.material_interface))
    assert mat.material_interface
assert mesh.get_editor_property('skeleton')
for nm in ['M_AoiBody','M_AoiFace','M_Studio']:
    m=lib.load_asset('/Game/Aoi/Materials/'+nm)
    u.log('AOI_MAT '+nm+' '+str([m.get_editor_property(k) for k in ['shading_model','two_sided']])+' '+str(edit.get_num_material_expressions(m))+' '+str(edit.get_scalar_parameter_names(m)))
    u.log('AOI_EMISSIVE '+str(edit.get_material_property_input_node(m,u.MaterialProperty.MP_EMISSIVE_COLOR)))
