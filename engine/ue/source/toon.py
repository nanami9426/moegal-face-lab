"""VRM4U UE5 MToon Lit. Fork only the texture inputs, leaving toon lighting and shadow paths intact."""
from pathlib import Path
import sys, unreal as u, json
home=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(home/'source'))
from paint import inject
lib=u.EditorAssetLibrary
e=u.MaterialEditingLibrary
u.AssetRegistryHelpers.get_asset_registry().scan_paths_synchronous(['/VRM4U','/Game'],True)
src='/VRM4U/MaterialUtil/UE5/'
dst='/Game/Aoi/Toon/'
lib.make_directory(dst)
def fork(old,name):
    assert not lib.does_asset_exist(dst+name), 'Use a clean staging project'
    item=lib.duplicate_asset(src+old,dst+name)
    assert item
    return item
def link(a,b,key):
    assert e.connect_material_expressions(a,'',b,key), (a.get_name(),b.get_name(),key)
def retarget(asset,name,to):
    fn=isinstance(asset,u.MaterialFunction)
    arr=e.get_material_function_expressions(asset) if fn else e.get_material_expressions(asset)
    hits=0
    for node in arr:
        if not isinstance(node,u.MaterialExpressionMaterialFunctionCall):continue
        f=node.get_editor_property('material_function')
        if f and f.get_name()==name:
            assert node.set_material_function(to)
            hits+=1
    assert hits==1,(asset.get_name(),hits)
def commit(item):
    if isinstance(item,u.MaterialFunction):e.update_material_function(item)
    elif isinstance(item,u.Material):e.recompile_material(item)
    else:e.update_material_instance(item)
    assert lib.save_loaded_asset(item,False)
def convert(suffix):
    fn=fork('MaterialFunction/MF_BaseColor','MF_Paint'+suffix)
    old=e.get_material_function_expressions(fn)
    ins=[]
    for node in old:
        if isinstance(node,u.MaterialExpressionTextureSampleParameter2D):
            tex=str(node.get_editor_property('parameter_name'))
            if tex not in ('gltf_tex_diffuse','mtoon_tex_Shade'):continue
            for other in old:
                names=e.get_material_expression_input_names(other)
                for idx,k in enumerate(e.get_inputs_for_material_function_expression(fn,other)):
                    if k!=node:continue
                    key=str(names[idx])
                    pin=e.get_input_node_output_name_for_material_expression(other,k)
                    u.log('AOI_WIRE '+str([tex,node.get_name(),str(pin),other.get_name(),key]))
                    ins.append((other,'' if key=='None' else key,tex))
    assert len(ins)==4
    ink,uv,expr,code=inject(fn,suffix=='Face',True)
    linear=code('Aoi | base color only','return pow(saturate(Ink.rgb),2.2);',dict(Ink=ink),-220,920)
    rgba=expr('AppendVector',-90,1070)
    link(linear,rgba,'A')
    link(expr('Constant',-230,1170,r=1.0),rgba,'B')
    for obj,key,kind in ins:link(rgba if kind=='gltf_tex_diffuse' else linear,obj,key)
    commit(fn)
    parent=fork('MaterialFunction/MF_VrmMToonBase','MF_VrmAoi'+suffix)
    retarget(parent,'MF_BaseColor',fn)
    commit(parent)
    master=fork('Material/M_VrmMToonBaseOpaque','M_VrmAoi'+suffix)
    retarget(master,'MF_VrmMToonBase',parent)
    e.set_base_material_usage(master,u.MaterialUsage.MATUSAGE_SKELETAL_MESH)
    commit(master)
    u.log('AOI_PARENT '+str([k for k in e.get_scalar_parameter_names(master) if str(k) in ['Tilt','Happy','Jaw','Smile','VowelE']]))
    for oldname,newname in [('MI_VrmMToonBaseLitOpaque','MI_Lit'),('MI_VrmMToonOptLitOpaque','MI_MToon')]:
        item=fork('Material/'+oldname,newname+suffix)
        e.set_material_instance_parent(item,master)
        commit(item)
        master=item
for key in ('Face','Body'):convert(key)
u.log('AOI_TOON_DONE')
