import unreal as u
p='/Game/Aoi/Materials'
lib=u.EditorAssetLibrary
edit=u.MaterialEditingLibrary
name='M_Studio'
m=lib.load_asset(p+'/'+name) if lib.does_asset_exist(p+'/'+name) else u.AssetToolsHelpers.get_asset_tools().create_asset(name,p,u.Material,u.MaterialFactoryNew())
edit.delete_all_material_expressions(m)
m.set_editor_property('shading_model',u.MaterialShadingModel.MSM_UNLIT)
m.set_editor_property('two_sided',True)
v=edit.create_material_expression(m,u.MaterialExpressionCustom,-390,-50)
v.set_editor_property('inputs',[])
v.set_editor_property('code',"""
float2 p=GetViewportUV(Parameters);
float2 d=(p-float2(.45,.45))*float2(1.45,1);
float3 sky=lerp(float3(.81,.841,.918),float3(.98,.876,.826),saturate(.10 + .88*p.y + .19*p.x));
sky+=float3(.096,.083,.079)*exp(-4.6*dot(d,d));
return pow(saturate(sky),2.2);""")
v.set_editor_property('output_type',u.CustomMaterialOutputType.CMOT_FLOAT3)
assert edit.connect_material_property(v,'',u.MaterialProperty.MP_EMISSIVE_COLOR)
edit.recompile_material(m)
lib.save_loaded_asset(m,False)
