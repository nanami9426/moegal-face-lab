"""Reopen an MToon scene in headless Blender, validate its camera/materials and render one PNG."""
from pathlib import Path
import argparse
import json
import sys

import bpy
import numpy as np

VIEWS = ('front', 'right', 'left', 'side', 'low_right', 'low_front', 'low_left')


def rgb_png(path):
    image = bpy.data.images.load(str(path), check_existing=False)
    try:
        image.colorspace_settings.name = 'Non-Color'
        width, height = image.size
        pixels = np.empty(width * height * 4, dtype=np.float32)
        image.pixels.foreach_get(pixels)
        return np.rint(pixels.reshape(height, width, 4)[:, :, :3] * 255).astype(np.int16)
    finally:
        bpy.data.images.remove(image)


def verify_materials(scene):
    mats = {slot.material for obj in scene.objects if obj.type == 'MESH'
            for slot in obj.material_slots if slot.material}
    if not mats:
        raise ValueError('Empty material set')
    records = []
    for mat in sorted(mats, key=lambda m: m.name):
        nodes = mat.node_tree.nodes
        if not nodes.get('Mtoon1Material.Mtoon1Output'):
            raise ValueError('Missing MToon output on ' + mat.name)
        image = nodes['Mtoon1BaseColorTexture.Image'].image
        if not image:
            continue
        if not image.packed_file:
            raise ValueError('Unpacked base image on ' + mat.name)
        maps = []
        for key in ('BaseColor', 'ShadeMultiply'):
            link = nodes['Mtoon1' + key + 'Texture.Uv'].inputs['UV Vector'].links[0]
            maps.append(link.from_node.uv_map)
        if not maps[0] or maps[0] != maps[1]:
            raise ValueError('Inconsistent color and shade UV on ' + mat.name)
        records.append(dict(material=mat.name, image=image.name, uv=maps[0]))
    return records


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output', type=Path)
    parser.add_argument('--view', choices=VIEWS, default='front')
    parser.add_argument('--reference', type=Path)
    parser.add_argument('--report', type=Path)
    args = parser.parse_args(sys.argv[sys.argv.index('--') + 1:])
    if not bpy.app.background or not bpy.data.filepath:
        parser.error('Pass a saved MToon.blend to Blender --background')
    output = args.output.resolve()
    if output.suffix.lower() != '.png' or (args.reference and args.reference.resolve() == output):
        parser.error('Use a separate PNG path for the new render')
    if args.report and args.report.suffix.lower() != '.json':
        parser.error('Report must be JSON')
    scene = bpy.context.scene
    if scene.camera.name != 'front' or scene.render.engine != 'BLENDER_EEVEE':
        raise ValueError('Expected front camera and EEVEE')
    for name in VIEWS:
        camera = scene.objects[name]
        if camera.type != 'CAMERA' or camera.data.type != 'ORTHO':
            raise ValueError('Missing orthographic camera ' + name)
    info = dict(blender=bpy.app.version_string, cameras=list(VIEWS), materials=verify_materials(scene),
                view=args.view, default_camera=scene.camera.name)
    output.parent.mkdir(parents=True, exist_ok=True)
    scene.camera = scene.objects[args.view]
    scene.render.filepath = str(output)
    bpy.context.view_layer.update()
    bpy.ops.render.render(write_still=True)
    if args.reference:
        new = rgb_png(output)
        ref = rgb_png(args.reference.resolve())
        if new.shape != ref.shape:
            raise ValueError('PNG dimensions differ')
        delta = np.abs(new - ref)
        info['comparison'] = dict(reference=args.reference.name, size=list(new.shape[:2][::-1]),
                                  max_abs_rgb=int(delta.max()), mean_abs_rgb=float(delta.mean()),
                                  different_pixels=int((delta.max(axis=2) != 0).sum()))
    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(json.dumps(info, indent=2), encoding='utf-8')
    print(json.dumps(info))


if __name__ == '__main__':
    main()
