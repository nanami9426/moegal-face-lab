"""CPU-side setup for headless EEVEE MToon 1.0 stills. Only the requested output directory is written."""
from pathlib import Path
import argparse
import hashlib
import json
import math
import os
import sys

sys.dont_write_bytecode = True
import bpy
import addon_utils
from mathutils import Vector


def args_from_cli():
    parser = argparse.ArgumentParser()
    parser.add_argument('glb', type=Path)
    parser.add_argument('frame', type=Path)
    parser.add_argument('outdir', type=Path)
    subset = parser.add_mutually_exclusive_group()
    subset.add_argument('--quick', action='store_true', help='Front and +45 degrees only')
    subset.add_argument('--low-only', action='store_true', help='Render the three upward looks only')
    parser.add_argument('--blend', action='store_true', help='Save a packed MToon.blend with front camera active')
    parser.add_argument('--size', type=int, default=1280)
    a = parser.parse_args(sys.argv[sys.argv.index('--') + 1:])
    if not bpy.app.background:
        parser.error('Run in a separate Blender --background process.')
    if not a.glb.is_file() or not a.frame.is_file() or a.glb.suffix.lower() != '.glb':
        parser.error('Provide a GLB and a camera JSON.')
    if not 64 <= a.size <= 8192:
        parser.error('Choose a render size from 64 to 8192.')
    a.glb, a.frame, a.outdir = (p.resolve() for p in (a.glb, a.frame, a.outdir))
    a.outdir.mkdir(exist_ok=True, parents=True)
    return a


def register():
    root = Path(__file__).resolve().parent
    candidates = [root / 'package']
    if os.environ.get('MTOON_PACKAGE'):
        candidates.insert(0, Path(os.environ['MTOON_PACKAGE']))
    package = next((p for p in candidates if (p / 'io_scene_vrm' / '__init__.py').is_file()), None)
    if not package:
        raise RuntimeError('Missing bpy-vrm-format 4.10.7. Place its package folder next to render.py or set MTOON_PACKAGE.')
    sys.path.insert(0, str(package.resolve()))
    addon = addon_utils.enable('io_scene_vrm', default_set=True, persistent=False)
    if not addon:
        raise RuntimeError('Unable to load io_scene_vrm from ' + str(package))
    return '.'.join(map(str, addon.bl_info['version']))


def linked(socket, kind):
    for link in socket.links:
        node = link.from_node
        if node.type == kind:
            return node
        for item in node.inputs:
            hit = linked(item, kind)
            if hit:
                return hit
    return None


def convert(mat, uvs):
    from io_scene_vrm.editor.extension_accessor import get_material_extension
    tree = mat.node_tree
    bsdf = next(node for node in tree.nodes if node.type == 'BSDF_PRINCIPLED')
    color = linked(bsdf.inputs['Base Color'], 'TEX_IMAGE')
    image = color.image if color else None
    authored_uv = linked(color.inputs['Vector'], 'UVMAP') if color else None
    uvname = authored_uv.uv_map if authored_uv else (uvs[0] if uvs else '')
    if image and uvname not in uvs:
        raise RuntimeError(f'{mat.name} requires {uvname}, but this mesh has {uvs}')
    double_sided = not mat.use_backface_culling
    factor = tuple(bsdf.inputs['Base Color'].default_value) if not color else (1., 1., 1., 1.)
    ext = get_material_extension(mat).mtoon1
    ext.enabled = True
    if not ext.enabled:
        raise RuntimeError('Could not instantiate MToon on ' + mat.name)
    ext.double_sided = double_sided
    ext.pbr_metallic_roughness.base_color_factor = factor
    ext.pbr_metallic_roughness.base_color_texture.index.source = image
    toon = ext.extensions.vrmc_materials_mtoon
    toon.shade_multiply_texture.index.source = image
    toon.shade_color_factor = tuple(v * k for v, k in zip(factor, (.87, .84, .86)))
    toon.shading_shift_factor = -.07
    toon.shading_toony_factor = .55
    toon.gi_equalization_factor = .84
    if image:
        tree = mat.node_tree
        source = tree.nodes.new('ShaderNodeUVMap')
        source.uv_map = uvname
        source.label = 'glTF Base Color | ' + uvname
        source.location = (-1860, 380)
        for key in ['BaseColor', 'ShadeMultiply']:
            sampler = tree.nodes['Mtoon1' + key + 'Texture.Uv']
            tree.links.new(source.outputs['UV'], sampler.inputs['UV Vector'])
    return dict(material=mat.name, image=image.name if image else None, uv=uvname,
                texCoord=uvs.index(uvname) if uvname else None, packed=bool(image and image.packed_file))


def sun(scene, label, axis, energy):
    light = bpy.data.lights.new(label, 'SUN')
    light.energy = energy
    light.angle = .50
    light.use_shadow = False
    obj = bpy.data.objects.new(label, light)
    scene.collection.objects.link(obj)
    obj.rotation_euler = (-Vector(axis)).to_track_quat('-Z', 'Y').to_euler()


def setup(scene, size):
    scene.render.engine = 'BLENDER_EEVEE'
    scene.eevee.taa_render_samples = 16
    scene.eevee.use_shadows = False
    scene.render.resolution_x = scene.render.resolution_y = size
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = 'PNG'
    scene.render.image_settings.color_mode = 'RGB'
    scene.render.image_settings.color_depth = '8'
    scene.render.film_transparent = False
    scene.view_settings.view_transform = 'Standard'
    scene.view_settings.look = 'None'
    scene.view_settings.exposure = 0
    scene.view_settings.gamma = 1
    scene.world = bpy.data.worlds.new('Soft ivory')
    if not scene.world.node_tree:
        scene.world.use_nodes = True
    bg = scene.world.node_tree.nodes.get('Background')
    bg.inputs['Color'].default_value = (.835, .855, .88, 1.)
    bg.inputs['Strength'].default_value = 1.
    sun(scene, 'Soft key', (-.35, -.86, .52), 1.75)
    sun(scene, 'Fill', (.69, -.4, .22), .72)
    bpy.context.preferences.filepaths.save_version = 0


def cameras(scene, frame):
    x, z = (float(p) for p in frame['center'])
    center = Vector((x, -float(frame['pivotZ']), z))
    span = float(frame['span'])
    if not (span > 0 and all(math.isfinite(v) for v in (*center, span))):
        raise ValueError('Frame must contain a positive span and a finite center.')
    result = {}
    specs = [('front', 0., 0.), ('right', 45., 0.), ('left', -45., 0.), ('side', 75., 0.),
             ('low_right', 24., -35.), ('low_front', 0., -35.), ('low_left', -24., -35.)]
    for name, yaw, pitch in specs:
        target = center.copy()
        if pitch:
            # Recenter the view between the eye surface and the neck, in source-frame units.
            target.y += span * .12
            target.z -= span * .025
        cam = bpy.data.cameras.new(name)
        cam.type = 'ORTHO'
        cam.ortho_scale = span * (1.26 if pitch else 1.)
        cam.clip_start, cam.clip_end = span * .001, span * 100
        obj = bpy.data.objects.new(name, cam)
        scene.collection.objects.link(obj)
        angle = math.radians(yaw)
        tilt = math.radians(pitch)
        normal = Vector((math.sin(angle) * math.cos(tilt), -math.cos(angle) * math.cos(tilt), math.sin(tilt)))
        obj['pitch_degrees'] = pitch
        obj['target'] = list(target)
        obj.location = target + normal * (span * 8)
        obj.rotation_euler = (-normal).to_track_quat('-Z', 'Y').to_euler()
        obj['yaw_degrees'] = yaw
        result[name] = obj
    return result


def save(scene, directory):
    bpy.ops.object.select_all(action='DESELECT')
    for screen in bpy.data.screens:
        for area in screen.areas:
            if area.type != 'VIEW_3D':
                continue
            space = area.spaces.active
            space.overlay.show_overlays = False
            space.show_gizmo = False
            space.region_3d.view_perspective = 'CAMERA'
            space.region_3d.view_camera_zoom = 0.
            # Blender resets RENDERED to solid on reload. MATERIAL persists and uses this same scene.
            space.shading.type = 'MATERIAL'
            space.shading.use_scene_world = True
            space.shading.use_scene_lights = True
            space.shading.use_scene_world_render = True
            space.shading.use_scene_lights_render = True
    scene.render.filepath = '//front.png'
    bpy.ops.file.pack_all()
    bpy.ops.wm.save_as_mainfile(filepath=str(directory / 'MToon.blend'), relative_remap=False)


def main():
    a = args_from_cli()
    frame = json.loads(a.frame.read_text(encoding='utf-8-sig'))
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    bpy.ops.import_scene.gltf(filepath=str(a.glb), import_pack_images=True, merge_vertices=False)
    for obj in scene.objects:
        if obj.type in {'LIGHT', 'CAMERA'}:
            obj.hide_render = True
    setup(scene, a.size)
    cams = cameras(scene, frame)
    version = register()
    try:
        slots = {}
        for obj in list(scene.objects):
            if obj.type == 'MESH':
                for slot in obj.material_slots:
                    if slot.material:
                        slots[slot.material] = [u.name for u in obj.data.uv_layers]
        if not slots:
            raise RuntimeError('GLB includes no mesh materials.')
        records = [convert(mat, uvs) for mat, uvs in slots.items()]
        views = ['front', 'right'] if a.quick else list(cams)
        if a.low_only:
            views = [name for name in cams if name.startswith('low_')]
        info = dict(input=a.glb.name, frame=frame, size=a.size, engine=scene.render.engine,
                    blender=bpy.app.version_string, vrm_addon=version, materials=records,
                    views={name: cams[name]['yaw_degrees'] for name in views})
        with a.glb.open('rb') as stream:
            info['glb_sha256'] = hashlib.file_digest(stream, 'sha256').hexdigest()
        info['samples'] = scene.eevee.taa_render_samples
        info['camera_parameters'] = {
            name: dict(yaw=obj['yaw_degrees'], pitch=obj['pitch_degrees'],
                       center=list(obj['target']), span=obj.data.ortho_scale, position=list(obj.location))
            for name, obj in cams.items()}
        info['color_transform'] = scene.view_settings.view_transform
        info['shadow_maps'] = scene.eevee.use_shadows
        info['lights'] = {o.name: o.data.energy for o in scene.objects if o.type == 'LIGHT' and not o.hide_render}
        print(json.dumps(info, ensure_ascii=True), flush=True)
        for name in views:
            scene.camera = cams[name]
            scene.render.filepath = str(a.outdir / (name + '.png'))
            bpy.context.view_layer.update()
            bpy.ops.render.render(write_still=True)
        scene.camera = cams['front']
        if a.blend:
            save(scene, a.outdir)
        (a.outdir / 'render.json').write_text(json.dumps(info, indent=2, ensure_ascii=False), encoding='utf-8')
    finally:
        addon_utils.disable('io_scene_vrm', default_set=True)


if __name__ == '__main__':
    main()




