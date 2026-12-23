"""Blender 5.2 background builder. The output contains shader nodes only, without scripted gaze drivers."""
from pathlib import Path
import hashlib
import json
import sys
import bpy
from mathutils import Vector


def pack(path, name):
    image = bpy.data.images.load(str(path), check_existing=False)
    image.name = name
    image.colorspace_settings.name = 'Non-Color'
    image.alpha_mode = 'CHANNEL_PACKED'
    image.pack()
    image.filepath_raw = '//' + name + '.png'
    return image


def make_group(iris, mask, fore, limits):
    tree = bpy.data.node_groups.new('Aoi • Gaze', 'ShaderNodeTree')
    link = tree.links.new

    def node(kind, name, x, y):
        n = tree.nodes.new(kind)
        n.name = n.label = name
        n.location = (x, y)
        n.width = 178
        return n

    def connect(socket, value):
        if isinstance(value, bpy.types.NodeSocket):
            link(value, socket)
        else:
            socket.default_value = value

    def operation(op, name, x, y, a, b, *, scalar=False):
        n = node('ShaderNodeMath' if scalar else 'ShaderNodeVectorMath', name, x, y)
        n.operation = op
        connect(n.inputs[0], a)
        connect(n.inputs[3 if op == 'SCALE' else 1], b)
        return n.outputs[1 if op == 'DISTANCE' else 0]

    def texture(image, name, x, y, uv):
        n = node('ShaderNodeTexImage', name, x, y)
        n.image = image
        n.extension = 'CLIP'
        n.interpolation = 'Linear'
        link(uv, n.inputs['Vector'])
        return n.outputs['Color'], n.outputs['Alpha']

    def gamma(color, exponent, x, y):
        n = node('ShaderNodeGamma', 'Power ' + str(round(exponent, 4)), x, y)
        link(color, n.inputs[0])
        n.inputs[1].default_value = exponent
        return n.outputs[0]

    for name, minimum, default in [('Follow', 0., 1.), ('Horizontal', -1., 0.), ('Vertical', -1., 0.)]:
        socket = tree.interface.new_socket(name=name, in_out='INPUT', socket_type='NodeSocketFloat')
        socket.min_value, socket.max_value, socket.default_value = minimum, 1., default
    tree.interface.new_socket(name='Neutral', in_out='INPUT', socket_type='NodeSocketColor')
    tree.interface.new_socket(name='UV', in_out='INPUT', socket_type='NodeSocketVector')
    tree.interface.new_socket(name='Color', in_out='OUTPUT', socket_type='NodeSocketColor')
    inp = node('NodeGroupInput', 'Controls', -1740, 650).outputs
    out = node('NodeGroupOutput', 'Face color', 1950, 450)
    direction = node('ShaderNodeVectorTransform', 'Camera in mesh space', -1740, 220)
    direction.vector_type = 'VECTOR'
    direction.convert_from, direction.convert_to = 'CAMERA', 'OBJECT'
    direction.inputs[0].default_value = (0., 0., -1.)
    xyz = node('ShaderNodeSeparateXYZ', 'Horizontal and vertical', -1510, 220)
    link(direction.outputs[0], xyz.inputs[0])
    channels = []
    for axis, control, y in [('X', 'Horizontal', 250), ('Z', 'Vertical', -30)]:
        tracked = operation('MULTIPLY', control + ' follow', -1290, y, xyz.outputs[axis], inp['Follow'], scalar=True)
        added = operation('ADD', control + ' manual', -1070, y, tracked, inp[control], scalar=True)
        limit = node('ShaderNodeClamp', control + ' limit', -850, y)
        limit.inputs[1].default_value = -1.
        limit.inputs[2].default_value = 1.
        link(added, limit.inputs[0])
        channels.append(limit.outputs[0])
    combine = node('ShaderNodeCombineXYZ', 'Gaze in UV space', -630, 140)
    for idx, value in enumerate(channels):
        link(value, combine.inputs[idx])
    amount = operation('MULTIPLY', 'Maximum excursion', -410, 120, combine.outputs[0], (*limits, 0.))
    uv = operation('SUBTRACT', 'Sample behind shift', -190, 120, inp['UV'], amount)
    moving, alpha = texture(iris, 'Moving iris', 40, 150, uv)
    sclera, aperture = texture(mask, 'Eye aperture', 40, 520, inp['UV'])
    fixed, transmission = texture(fore, 'Fixed foreground', 40, 890, inp['UV'])
    white = operation('SUBTRACT', 'Sclera visible', 265, 65, 1., alpha, scalar=True)
    back = operation('SCALE', 'Under iris', 480, 250, sclera, white)
    ink = operation('ADD', 'Iris over sclera', 685, 250, moving, back)
    shaded = operation('SCALE', 'Lid attenuation', 895, 380, ink, transmission)
    art = operation('ADD', 'Stationary lashes', 1105, 570, shaded, fixed)
    shifted = operation('ADD', 'sRGB offset', 1300, 570, art, (.055, .055, .055))
    unit = operation('SCALE', 'sRGB denominator', 1505, 570, shifted, 1. / 1.055)
    corrected = gamma(unit, 2.4, 1710, 570)
    magnitude = operation('DISTANCE', 'Gaze excursion', 650, -100, amount, (0., 0., 0.))
    active = operation('GREATER_THAN', 'Exact neutral bypass', 860, -100, magnitude, 1.e-6, scalar=True)
    exposed = operation('GREATER_THAN', 'Protect opaque lids', 1090, 100, transmission, 1.e-6, scalar=True)
    visibility = operation('MULTIPLY', 'Opening', 1310, 100, exposed, aperture, scalar=True)
    weight = operation('MULTIPLY', 'Apply inside eyes', 1510, 100, active, visibility, scalar=True)
    final = node('ShaderNodeMixRGB', 'Original material elsewhere', 1935, 435)
    out.location.x = 2150
    link(weight, final.inputs[0])
    link(inp['Neutral'], final.inputs[1])
    link(corrected, final.inputs[2])
    link(final.outputs[0], out.inputs[0])
    return tree


def main():
    if not bpy.app.background:
        raise RuntimeError('Run Blender in the background')
    args = sys.argv[sys.argv.index('--') + 1:]
    cache, outdir = (Path(a).resolve() for a in args[:2])
    scene = bpy.context.scene
    if (outdir / 'Eyes.blend').resolve() == Path(bpy.data.filepath).resolve():
        raise ValueError('The source must be a different file')
    data = json.loads((cache / 'data.json').read_text(encoding='utf-8'))
    mat = bpy.data.materials['AutoFace']
    tree = mat.node_tree
    base, shade = (tree.nodes['Mtoon1' + key + 'Texture.Image'] for key in ('BaseColor', 'ShadeMultiply'))
    if not base.image or base.image != shade.image or not base.image.packed_file:
        raise RuntimeError('Requires a packed matching MToon AutoFace material')
    data['loaded_face_sha256'] = hashlib.sha256(base.image.packed_file.data).hexdigest()
    if data['loaded_face_sha256'] != data['face_sha256']:
        raise ValueError('Face.png does not match the neutral face packed in the supplied MToon file')
    uv = tree.nodes['Mtoon1BaseColorTexture.Uv'].inputs['UV Vector'].links[0].from_socket
    if uv.node.type != 'UVMAP' or not uv.node.uv_map:
        raise RuntimeError('Expected an explicit UV map for the AutoFace material')
    dest = [link.to_socket for node in (base, shade) for link in list(node.outputs['Color'].links)]
    iris = pack(cache / 'Iris.png', 'Aoi_Iris_Motion')
    mask = pack(cache / 'Aperture.png', 'Aoi_Sclera_Aperture')
    fore = pack(cache / 'Foreground.png', 'Aoi_Eye_Foreground')
    gaze = tree.nodes.new('ShaderNodeGroup')
    gaze.node_tree = make_group(iris, mask, fore, data['limit_uv'])
    gaze.name = 'Aoi Gaze'
    gaze.label = 'Aoi Gaze  |  视线控制'
    gaze.width = 275
    gaze.location = (-1300, 910)
    gaze.use_custom_color = True
    gaze.color = (.12, .34, .32)
    tree.links.new(base.outputs['Color'], gaze.inputs['Neutral'])
    tree.links.new(uv, gaze.inputs['UV'])
    for socket in dest:
        tree.links.new(gaze.outputs['Color'], socket)
    for n in tree.nodes:
        n.select = n == gaze
    tree.nodes.active = gaze
    target = next(o for o in scene.objects if o.type == 'MESH' and mat.name in o.data.materials)
    bpy.context.view_layer.objects.active = target
    target.active_material_index = target.data.materials.find(mat.name)
    target.select_set(True)
    scene.camera = scene.objects['front']
    # Store a close-up pivot for free orbit instead of Blender's default origin at the feet.
    front = scene.camera
    aim = front.get('target')
    if aim is None:
        aim = front.location + (front.matrix_world.to_3x3() @ Vector((0., 0., -8. * front.data.ortho_scale)))
    for screen in bpy.data.screens:
        for area in screen.areas:
            if area.type != 'VIEW_3D':
                continue
            view = area.spaces.active.region_3d
            view.view_location = aim
            view.view_distance = 1.70 * front.data.ortho_scale
            view.view_rotation = front.matrix_world.to_quaternion()
    bpy.context.preferences.filepaths.save_version = 0
    scene.render.filepath = '//Eyes_render.png'
    bpy.context.view_layer.update()
    bpy.ops.wm.save_as_mainfile(filepath=str(outdir / 'Eyes.blend'), relative_remap=False)
    data['material'], data['node'], data['uv_map'] = mat.name, gaze.name, uv.node.uv_map
    (outdir / 'eyes.json').write_text(json.dumps(data, indent=2), encoding='utf-8')
    print('Saved gaze preview', outdir / 'Eyes.blend', flush=True)
    if '--review' in args:
        review = outdir / 'review'
        review.mkdir(exist_ok=True)
        for name in ('front', 'right', 'low_right', 'left', 'side'):
            if name not in scene.objects:
                continue
            scene.camera = scene.objects[name]
            for on in (False, True):
                gaze.inputs['Follow'].default_value = float(on)
                scene.render.filepath = str(review / (name + ('_on.png' if on else '_off.png')))
                bpy.context.view_layer.update()
                bpy.ops.render.render(write_still=True)


if __name__ == '__main__':
    main()

