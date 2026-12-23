import bpy,os,sys,json,struct,hashlib
from pathlib import Path
import numpy as np
from mathutils import Vector,Quaternion
HERE=Path(__file__).resolve().parent
SRC=HERE.parent/'release/game/Aoi.glb'
import argparse
parser=argparse.ArgumentParser(description='Prepare or verify an editable Blender asset.')
parser.add_argument('--input',type=Path,default=SRC)
parser.add_argument('--out',type=Path,default=HERE)
args=parser.parse_args(sys.argv[sys.argv.index('--')+1:] if '--' in sys.argv else [])
SRC=args.input.resolve(strict=True)
HERE=args.out.resolve()
HERE.mkdir(exist_ok=True,parents=True)
DST=HERE/'Editable.blend'
os.chdir(HERE)
def sha(data):return hashlib.sha256(data).hexdigest()
raw=SRC.read_bytes()
size=struct.unpack_from('<I',raw,12)[0]
g=json.loads(raw[20:20+size])
binary=memoryview(raw)[28+size:]
def view(idx):
    v=g['bufferViews'][idx]
    start=v.get('byteOffset',0)
    return binary[start:start+v['byteLength']]
def coords(points,attr='co',size=3):
    a=np.empty((len(points),size),dtype='f4')
    points.foreach_get(attr,a.ravel())
    assert np.isfinite(a).all()
    return a
def audit():
    assert not bpy.data.actions
    scene=bpy.context.scene
    obj=bpy.context.view_layer.objects.active
    assert obj and obj.type=='MESH' and obj.select_get()
    arm=next(o for o in scene.objects if o.type=='ARMATURE')
    assert len(scene.objects)==2 and any(mod.type=='ARMATURE' and mod.object==arm for mod in obj.modifiers)
    mesh=obj.data
    assert mesh.has_custom_normals
    bone_names=[b.name for b in arm.data.bones]
    assert set(bone_names)==set(g['nodes'][i]['name'] for i in g['skins'][0]['joints'])
    keys=mesh.shape_keys.key_blocks
    assert [k.name for k in keys[1:]]==g['meshes'][0]['extras']['targetNames'] and len(keys)>1
    basis=coords(keys[0].data)
    targets={}
    for k in keys[1:]:
        assert k.value==0 and not k.mute
        p=coords(k.data)
        length=np.linalg.norm(p-basis,axis=1)
        assert length.max()>1.e-6
        targets[k.name]=dict(sha256=sha(p),peak=float(length.max()),moved=int((length>1e-6).sum()))
    expected=sorted(sha(view(im['bufferView'])) for im in g['images'])
    images={im.name:dict(size=list(im.size),sha256=sha(im.packed_file.data)) for im in bpy.data.images if im.packed_file}
    assert sorted(i['sha256'] for i in images.values())==expected,(images,expected)
    assert len(mesh.uv_layers)==2
    assert [m.name for m in mesh.materials]==['AutoBody','AutoFace']
    assert any(n.type=='UVMAP' and n.uv_map==mesh.uv_layers[1].name for n in mesh.materials[1].node_tree.nodes)
    areas=bpy.context.screen.areas
    props=next(a.spaces.active for a in areas if a.type=='PROPERTIES')
    space=next(a.spaces.active for a in areas if a.type=='VIEW_3D')
    rv=space.region_3d
    ui=dict(mode=space.shading.type,perspective=rv.view_perspective,rotation=list(rv.view_rotation),
            center=list(rv.view_location),distance=rv.view_distance,lens=space.lens,
            overlays=space.overlay.show_overlays,bones=space.overlay.show_bones,
            properties=props.context,armature_hidden=arm.hide_get(),selected_key=obj.active_shape_key.name)
    print('LAYOUT',ui,flush=True)
    return dict(source=SRC.name,source_sha256=sha(raw),vertices=len(mesh.vertices),faces=len(mesh.polygons),
                normals=sha(coords(mesh.corner_normals,'vector')),custom=mesh.has_custom_normals,
                uv={x.name:sha(coords(x.data,'uv',2)) for x in mesh.uv_layers},objects=[o.name for o in scene.objects],
                groups=[vg.name for vg in obj.vertex_groups],bones=bone_names,keys=targets,basis=sha(basis),
                packed=images,layout=ui,actions=len(bpy.data.actions))

