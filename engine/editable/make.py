import sys
from pathlib import Path
sys.dont_write_bytecode=True
sys.path.insert(0,str(Path(__file__).resolve().parent))
from checks import *

bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.context.preferences.filepaths.save_version=0
bpy.ops.import_scene.gltf(filepath=str(SRC),merge_vertices=False,import_shading='NORMALS',
        import_pack_images=True,disable_bone_shape=True,guess_original_bind_pose=True)
scene=bpy.context.scene
obj=next(o for o in scene.objects if o.type=='MESH')
arm=next(o for o in scene.objects if o.type=='ARMATURE')
bpy.ops.object.select_all(action='DESELECT')
bpy.context.view_layer.objects.active=obj
obj.select_set(True)
arm.hide_set(True)
obj.active_shape_key_index=1
obj.show_only_shape_key=False
scene.view_settings.view_transform='Standard'
bpy.context.view_layer.update()
base=coords(obj.data.shape_keys.key_blocks[0].data)
def center(name):
    delta=coords(obj.data.shape_keys.key_blocks[name].data)-base
    hit=base[np.linalg.norm(delta,axis=1)>1.e-6]
    return np.median(hit,axis=0)
eye0,eye1,mouth=center('Blink_R'),center('Blink_L'),center('Viseme_A')
face_center=(eye0+eye1)*.36+mouth*.28
face_distance=float(np.linalg.norm(eye1-eye0)*4.8)
for area in bpy.context.screen.areas:
    s=area.spaces.active
    if area.type=='VIEW_3D':
        s.shading.type='MATERIAL'
        s.shading.use_scene_lights=False
        s.shading.use_scene_world=False
        s.shading.studiolight_background_alpha=0
        s.overlay.show_bones=False
        s.overlay.show_overlays=False
        s.clip_start=.001
        s.clip_end=100
        s.lens=50
        rv=s.region_3d
        rv.view_perspective='ORTHO'
        rv.view_rotation=Quaternion((1,0,0),1.5707963267948966)
        rv.view_location=obj.matrix_world @ Vector(face_center.tolist())
        rv.view_distance=face_distance
    elif area.type=='PROPERTIES':
        s.context='DATA'
bpy.ops.file.pack_all()
before=audit()
(HERE/'import.json').write_text(json.dumps(before,indent=2),encoding='utf8')
bpy.ops.wm.save_as_mainfile(filepath=str(DST),compress=True,relative_remap=True)

