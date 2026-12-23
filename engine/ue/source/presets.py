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
face=lib.load_asset(path+'/M_AoiFace')
u.log('AOI_PARAMS '+str(edit.get_scalar_parameter_names(face)))
# Keep this data in sync with the component's AoiPresetTable.inl via sync_presets.py.
soft_looks = {
    'Neutral': {},
    'Joy': {'Happy': .34, 'Smile': .46, 'Jaw': .18, 'Brow': (.14, .14)},
    'Angry': {'Tilt': .34, 'Brow': (-.20, -.20), 'Smile': -.51, 'Blink': (.065, .065)},
    'Sad': {'Tilt': -.36, 'Brow': (-.10, -.10), 'Smile': -.64, 'Blink': (.12, .12), 'Gaze': (0., -.08)},
    'Surprise': {'Brow': (.40, .40), 'VowelO': .65, 'Smile': -.24},
    'Wink': {'Blink': (1., 0.), 'Brow': (.055, .17), 'Smile': .34, 'Jaw': .10},
}
bold_looks={'Neutral':{},'Joy':{'Happy':1,'Smile':.88,'Jaw':.42,'Brow':(.28,.28),'Blink':(1,1)},
    'Angry':{'Tilt':.92,'Brow':(-.42,-.42),'Smile':-.7,'Blink':(.18,.18)},
    'Sad':{'Tilt':-.95,'Brow':(-.22,-.22),'Smile':-.86,'Gaze':(.12,-.33),'Blink':(.23,.23)},
    'Surprise':{'Brow':(.84,.84),'VowelO':.82},'Wink':{'Blink':(1,0),'Brow':(.18,.38),'Smile':.7,'Jaw':.24}}
looks = dict(soft_looks)
looks.update({'Bold_'+name: pose for name,pose in bold_looks.items() if name!='Neutral'})
for i,k in enumerate('AIUEO'):
    looks['Vowel_'+k]={'AIU':tuple(float(j==i) for j in range(3))} if i<3 else {'Vowel'+k:1}
folder='/Game/Aoi/Presets';lib.make_directory(folder)
for style,settings in looks.items():
    name='MI_'+style
    inst=lib.load_asset(folder+'/'+name) if lib.does_asset_exist(folder+'/'+name) else tools.create_asset(name,folder,u.MaterialInstanceConstant,u.MaterialInstanceConstantFactoryNew())
    edit.set_material_instance_parent(inst,face)
    edit.clear_all_material_instance_parameters(inst)
    edit.update_material_instance(inst)
    for key,v in settings.items():
        if isinstance(v,tuple):edit.set_material_instance_vector_parameter_value(inst,key,u.LinearColor(*(list(v)+[0]*(4-len(v)))))
        else:edit.set_material_instance_scalar_parameter_value(inst,key,float(v))
    edit.update_material_instance(inst)
    lib.save_loaded_asset(inst,False)
    for key,v in settings.items():
        seen=edit.get_material_instance_vector_parameter_value(inst,key).r if isinstance(v,tuple) else edit.get_material_instance_scalar_parameter_value(inst,key)
        u.log('AOI_READ '+name+' '+key+' '+str(seen))
        assert abs(seen-(v[0] if isinstance(v,tuple) else v))<.001
(src/'presets.json').write_text(json.dumps(looks,indent=2),encoding='utf8')
u.log('AOI_MATERIALS_DONE')

