import sys
from pathlib import Path
sys.dont_write_bytecode=True
sys.path.insert(0,str(Path(__file__).resolve().parent))
from checks import *

bpy.ops.wm.open_mainfile(filepath=str(DST),load_ui=True,use_scripts=False)
before=json.loads((HERE/'import.json').read_text(encoding='utf8'))
after=audit()
(HERE/'reopen.json').write_text(json.dumps(after,indent=2),encoding='utf8')
diff=[k for k in before if before[k]!=after[k]]
print('DIFF',diff,flush=True)
assert not diff,diff
ui=after['layout']
assert ui['mode']=='MATERIAL' and ui['properties']=='DATA' and ui['perspective']=='ORTHO'
assert not ui['overlays'] and not ui['bones'] and ui['armature_hidden']
obj=bpy.context.view_layer.objects.active
def evaluated():
    bpy.context.view_layer.update()
    return coords(obj.evaluated_get(bpy.context.evaluated_depsgraph_get()).data.vertices)
neutral=evaluated()
tested={}
for k in obj.data.shape_keys.key_blocks[1:]:
    k.value=1
    positions=evaluated()
    movement=np.linalg.norm(positions-neutral,axis=1)
    assert movement.max()>1e-6,k.name
    tested[k.name]=float(movement.max())
    k.value=0
assert np.max(np.abs(evaluated()-neutral))<1e-6
(HERE/'validation.json').write_text(json.dumps(dict(file=DST.name,sha256=sha(DST.read_bytes()),bytes=DST.stat().st_size,changed_fields=diff,evaluated_peaks=tested),indent=2),encoding='utf8')
print('CHECKS OK',len(tested))

