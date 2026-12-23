"""Blender headless import audit. Requires Aoi.glb and attach.json in one folder."""
from pathlib import Path
import hashlib
import json
import sys

import bpy
import numpy as np

assert bpy.app.background
folder = Path(sys.argv[sys.argv.index("--")+1]).resolve()
file = folder/"Aoi.glb"
meta = json.loads((folder/"attach.json").read_text(encoding="utf8"))
assert hashlib.sha256(file.read_bytes()).hexdigest() == meta["output_sha256"]
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=str(file), merge_vertices=False)
mesh, = [o.data for o in bpy.context.scene.objects if o.type=="MESH"]
idx = mesh.materials.find("AutoFace")
assert idx >= 0 and len(mesh.uv_layers)==2 and len(mesh.polygons)==meta["triangles"]
nodes = mesh.materials[idx].node_tree.nodes
assert any(n.type=="UVMAP" and n.uv_map==mesh.uv_layers[1].name for n in nodes)
assert not any(n.type=="NORMAL_MAP" for n in nodes)
face = np.empty(len(mesh.polygons),"i4")
mesh.polygons.foreach_get("material_index",face)
assert (face==idx).sum() == meta["face_triangles"]
mask = np.repeat(face==idx,3)
loop = np.empty(len(mesh.loops),"i4")
mesh.loops.foreach_get("vertex_index",loop)
xyz = np.empty((len(mesh.vertices),3),"f4")
mesh.vertices.foreach_get("co",xyz.ravel())
uv = np.empty((len(mesh.loops),2),"f4")
mesh.uv_layers[1].data.foreach_get("uv",uv.ravel())
frame = meta["frame"]
# Blender V points up. The importer must have converted the GLB V axis.
raw=file.read_bytes()
u32=lambda i:int.from_bytes(raw[i:i+4],'little')
length=u32(12)
doc=json.loads(raw[20:20+length])
a=doc['accessors'][doc['meshes'][0]['primitives'][1]['indices']]
off=28+length+doc['bufferViews'][a['bufferView']].get('byteOffset',0)+a.get('byteOffset',0)
ids=np.frombuffer(raw,'<u4' if a['componentType']==5125 else '<u2',a['count'],off)
c=np.load(folder/'uv1.npz')
expected=c['uv'][np.searchsorted(c['live'],ids)]
expected[:,1]=1.-expected[:,1]
error = float(np.abs(uv[mask]-expected).max())
assert error < 1e-6
report=json.dumps(dict(blender=bpy.app.version_string,uv1=mesh.uv_layers[1].name,
                      auto_face_triangles=meta["face_triangles"],max_uv_error=error))
print(report)
(folder/'blender_import.json').write_text(report,encoding='utf8')
