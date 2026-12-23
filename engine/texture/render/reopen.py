import bpy
from pathlib import Path
s=bpy.context.scene
print('texts', list(bpy.data.texts))
print([(space.region_3d.view_perspective, tuple(space.region_3d.view_location), space.region_3d.view_distance) for space in [a.spaces.active for a in bpy.context.window.screen.areas if a.type=='VIEW_3D']])
print('images',[(i.name, bool(i.packed_file)) for i in bpy.data.images])
node=bpy.data.materials['AutoFace'].node_tree.nodes['Aoi Gaze']
print('node',node.name,[(i.name,i.default_value) for i in node.inputs[:3]])
for name,x,y in [('front',0.,0.),('manual',.7,.6),('right',0.,0.)]:
    node.inputs['Horizontal'].default_value=x
    node.inputs['Vertical'].default_value=y
    if name=='right':s.camera=s.objects['right']
    s.render.filepath=str(Path(bpy.data.filepath).parent/('reopen_'+name+'.png'))
    bpy.ops.render.render(write_still=True)
