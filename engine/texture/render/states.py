"""Offline state proof. Switch only the two MToon base colour inputs, no scene save."""
import bpy,json,sys
from pathlib import Path
folder=Path(sys.argv[sys.argv.index('--')+1])
keys=json.loads((folder/'poses.json').read_text())
scene=bpy.context.scene
nodes=bpy.data.materials['AutoFace'].node_tree.nodes
for key in keys:
    image=bpy.data.images.load(str(folder/(key+'.png')),check_existing=False)
    for part in ['BaseColor','ShadeMultiply']:
        nodes['Mtoon1'+part+'Texture.Image'].image=image
    for name in (['front','low_right'] if key=='closed' else ['front']):
        scene.camera=scene.objects[name]
        scene.render.filepath=str(folder/(key+'_'+name+'.png'))
        bpy.context.view_layer.update()
        bpy.ops.render.render(write_still=True)
