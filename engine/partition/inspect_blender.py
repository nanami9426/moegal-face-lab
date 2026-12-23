"""Round-trip an inspection asset through the Blender importer. Does not save a scene."""
import bpy,sys,json,numpy as np
from pathlib import Path
src,path=map(lambda p:Path(p).resolve(),sys.argv[sys.argv.index('--')+1:])
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=str(src))
objs=[o for o in bpy.context.scene.objects if o.type=='MESH']
out=[]
for o in objs:
    m=o.data
    ids=np.empty(len(m.polygons),'i4')
    m.polygons.foreach_get('material_index',ids)
    materials={q.name:int((ids==i).sum()) for i,q in enumerate(m.materials)}
    uvs=[v.name for v in m.uv_layers]
    out.append(dict(name=o.name,vertices=len(m.vertices),triangles=len(ids),uv_layers=uvs,materials=materials))
images=[im.name for im in bpy.data.images if im.packed_file]
q={'blender':bpy.app.version_string,'meshes':out,'packed_images':images}
assert sum(a['triangles'] for a in out)==1992376
assert any(len(a['uv_layers'])==2 and a['materials'].get('AutoFace | Inspection')==19420 for a in out)
path.write_text(json.dumps(q,indent=2),encoding='utf8')
print(q)
