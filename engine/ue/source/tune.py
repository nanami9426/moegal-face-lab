"""Configure VRM4U UE5 Lit for the Aoi texture sets and check all runtime dependencies."""
from pathlib import Path
import unreal as u,json
root=Path(__file__).resolve().parents[1]
lib=u.EditorAssetLibrary
e=u.MaterialEditingLibrary
reg=u.AssetRegistryHelpers.get_asset_registry()
reg.scan_paths_synchronous(['/VRM4U','/Game'],True)
path='/Game/Aoi/Toon/'
params={'mtoon_ShadeShift':-.07,'mtoon_ShadeToony':.55,'mtoon_ReceiveShadowRate':1.,'bVRM10Mode':1.,'mtoon_LightColorAttenuation':0.,'BaseColorRate':0.17,'bOpaque':1.}
color=(.87,.84,.86,1.)
switches=dict(bUseLight=True,bUseShadeColor=True,bUseUvAnim=False,bUseNormalmap=False,bUseMatCap=False,bUseRimLight=False,bUseEmissiveMap=False,bUseFOVFix=False,bUseFOVScale=False,bUseFilmTonemapInverse=False,bDivAdaptation=False,bUseZOffset=False,bUseShadowmap=False,bUseVertexNormalForShadeColor=True,bUseLightForce=True,bUseCustomBaseColorRate=True,bUseOutlineOnly=False)
data={}
for what in ['Body','Face']:
    parent=lib.load_asset(path+'M_VrmAoi'+what)
    item=lib.load_asset(path+'MI_MToon'+what)
    assert item and parent
    if what=='Face':
        assert {'Jaw','Smile','Happy','Tilt','VowelE','VowelO'}<=set(map(str,e.get_scalar_parameter_names(parent)))
        assert {'Gaze','Brow','AIU','Blink'}<=set(map(str,e.get_vector_parameter_names(parent)))
    for key,value in switches.items():
        e.set_material_instance_static_switch_parameter_value(item,key,value,update_material_instance=False)
    e.update_material_instance(item)
    for key,value in params.items():
        e.set_material_instance_scalar_parameter_value(item,key,value)
    e.set_material_instance_vector_parameter_value(item,'mtoon_ShadeColor',u.LinearColor(*color))
    e.update_material_instance(item)
    lib.save_loaded_asset(item,False)
    state={key:e.get_material_instance_static_switch_parameter_value(item,key) for key in switches}
    scalars={k:e.get_material_instance_scalar_parameter_value(item,k) for k in params}
    u.log('AOI_SWITCHES '+str(state))
    u.log('AOI_SCALARS '+str(scalars))
    u.log('AOI_SHADE '+str(e.get_material_instance_vector_parameter_value(item,'mtoon_ShadeColor')))
    data[what]=dict(switches=state,scalars=scalars,shade=color)
    assert state['bUseLight'] and state['bUseShadeColor']
todo=[path+'MI_MToonFace',path+'MI_MToonBody']
seen=set()
while todo:
    p=todo.pop()
    if p in seen: continue
    seen.add(p)
    for key in reg.get_dependencies(p,u.AssetRegistryDependencyOptions(include_hard_package_references=True,include_soft_package_references=True)) or []:
        if str(key).startswith(('/Game/','/VRM4U/')):todo.append(str(key))
data['dependencies']=sorted(seen)
(root/'logs/tune.json').write_text(json.dumps(data,indent=2))
u.log('AOI_DEPENDENCIES '+str(len(seen)))


