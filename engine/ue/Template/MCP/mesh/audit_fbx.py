"""Blender batch check. Compare FBX file and a clean re-import against both GLBs."""
from pathlib import Path
import sys,json
import numpy as np
import bpy
from io_scene_fbx import parse_fbx
sys.dont_write_bytecode=True
sys.path.insert(0,str(Path(__file__).resolve().parent))
from fix import Model, require, sha, angle, stats, guard
from ue_export import reset, objects, array, bounds

def fbx_stream(path):
    doc,version=parse_fbx.parse(str(path))
    geom,=[g for t in doc.elems if t.id==b'Objects' for g in t.elems if g.id==b'Geometry']
    get=lambda o,k:next(x for x in o.elems if x.id==k)
    prop=lambda o,k:get(o,k).props[0]
    verts=np.asarray(prop(geom,b'Vertices')).reshape(-1,3)
    loop=np.asarray(prop(geom,b'PolygonVertexIndex')).copy()
    require(np.array_equal(loop<0,np.arange(len(loop))%3==2),'FBX topology')
    loop[loop<0]^=-1
    layer=get(geom,b'LayerElementNormal')
    require(prop(layer,b'MappingInformationType')==b'ByPolygonVertex','Expected per-corner normals')
    dirs=np.asarray(prop(layer,b'Normals')).reshape(-1,3)
    mode=prop(layer,b'ReferenceInformationType')
    if mode==b'IndexToDirect':
        dirs=dirs[np.asarray(prop(layer,b'NormalsIndex'))]
    else:
        require(mode==b'Direct','Unsupported FBX normals')
    return verts[loop],dirs

def readback(path):
    reset()
    bpy.ops.import_scene.fbx(filepath=str(path),use_anim=False,use_image_search=False,use_custom_normals=True)
    _,obj=objects()
    mesh=obj.data
    loop=array(mesh.loops,'vertex_index',1,'i4')
    dirs=array(mesh.corner_normals,'vector',3)@np.array(obj.matrix_world.to_quaternion().to_matrix()).T
    require(mesh.has_custom_normals,'No custom FBX normals after reimport')
    return bounds(obj)[loop],dirs

def check(ref,dst,path):
    original=Model(ref)
    revised=Model(dst)
    require(original.g==revised.g,'GLB schema changed')
    index=original.prims[1]['attributes']['NORMAL']
    accessor=original.g['accessors'][index]
    view=original.g['bufferViews'][accessor['bufferView']]
    lo=view['byteOffset']
    hi=lo+view['byteLength']
    require(original.raw[:lo]==revised.raw[:lo] and original.raw[hi:]==revised.raw[hi:],'Unrelated changes')
    def corners(model,attr,i):
        return model.vertices(i,attr)[model.triangles(i).ravel()][:,[2,0,1]].astype(float)
    pos=np.concatenate([corners(original,'POSITION',i) for i in (0,1)])*100.
    new=corners(revised,'NORMAL',1)
    old=corners(original,'NORMAL',1)
    change=(new!=old).any(axis=1)
    protect=(guard(original)[0]==0)[original.triangles(1).ravel()]
    require(change.any() and not (change&protect).any(),'Missing corrections or affected boundary')
    delta=angle(new,old)
    report=dict(source_sha256=original.hash,result_sha256=revised.hash,fbx_sha256=sha(path.read_bytes()),
                blender=bpy.app.version_string,axes='FBX XYZ = glTF ZXY',face_corners=len(new),
                changed_corners=int(change.sum()),protected_corners=int(protect.sum()),
                changed_vs_original_deg=stats(delta[change]))
    for name,reader in [('fbx_encoded',fbx_stream),('blender_reimport',readback)]:
        xyz,d=reader(path)
        err=float(np.abs(xyz-pos).max())
        require(d.shape==xyz.shape and err<.001, 'FBX corner order or position')
        face=d[-len(new):]
        lengths=np.linalg.norm(face,axis=1)
        post=angle(face,new)
        pre=angle(face,old)
        result=dict(position_error_cm=err,face_min_length=float(lengths.min()),
            face_max_length=float(lengths.max()),body_invalid_normals=int((np.linalg.norm(d[:-len(new)],axis=1)<.99).sum()),
            all_face_error_deg=stats(post),corrected_error_deg=stats(post[change]),
            protected_error_deg=stats(post[protect]),outside_error_deg=stats(post[~change]),
            corrected_vs_original_deg=stats(pre[change]),over_1deg=int((post>1).sum()),
            closer_to_new_for_corrections_over_1deg=float(np.mean(post[delta>1]<pre[delta>1])) if (delta>1).any() else None)
        print(name,result,flush=True)
        report[name]=result
        require(abs(lengths-1).max()<.001 and post.max()<1,'Excessive FBX normal error')
    (path.parent/'normals_fbx.json').write_text(json.dumps(report,indent=2,allow_nan=False),encoding='utf8')
    print('PASS custom FBX normals')

if __name__=='__main__':
    require(bpy.app.background,'Run Blender in background mode')
    check(*(Path(a).resolve() for a in sys.argv[sys.argv.index('--')+1:]))

