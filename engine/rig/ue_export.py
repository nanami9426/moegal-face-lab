"""Blender 5.2 headless GLB -> centimeter FBX and a fresh import audit."""
from pathlib import Path
import sys,json,math
import bpy
import numpy as np
from mathutils import Matrix,Quaternion
sys.dont_write_bytecode=True
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
from build import Model

def reset():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    sc=bpy.context.scene
    sc.unit_settings.system='METRIC'
    sc.unit_settings.scale_length=.01

def objects():
    arm,=[o for o in bpy.context.scene.objects if o.type=='ARMATURE']
    obj,=[o for o in bpy.context.scene.objects if o.type=='MESH']
    assert obj.find_armature()==arm and len(arm.data.bones)==23
    assert [b.name for b in arm.data.bones if not b.parent]==['Root']
    return arm,obj

def array(seq,field,k=1,dtype='f4'):
    a=np.empty((len(seq),k),dtype)
    seq.foreach_get(field,a.ravel())
    return a if k!=1 else a.ravel()

def weights(obj):
    names=sorted(g.name for g in obj.vertex_groups)
    indices=[names.index(g.name) for g in obj.vertex_groups]
    w=np.zeros((len(obj.data.vertices),len(names)),'f4')
    for vertex in obj.data.vertices:
        for group in vertex.groups:
            w[vertex.index,indices[group.group]]=group.weight
    assert np.max(abs(w.sum(1)-1.))<2.e-5 and np.max((w>0).sum(1))<=4
    return {n:w[:,i] for i,n in enumerate(names) if w[:,i].max()>0}

def bounds(obj):
    x=array(obj.data.vertices,'co',3)
    m=np.array(obj.matrix_world)
    return x@m[:3,:3].T+m[:3,3]

def points(arm):
    return {b.name:np.array(arm.matrix_world@b.head_local) for b in arm.data.bones}

def capture(arm,obj):
    mesh=obj.data
    xyz=bounds(obj)
    loop=array(mesh.loops,'vertex_index',1,'i4')
    mat=array(mesh.polygons,'material_index',1,'i4')
    assert len(mesh.uv_layers)==2 and len(loop)==3*len(mat)
    assert [m.name for m in mesh.materials]==['AutoBody','AutoFace']
    uv=[array(layer.data,'uv',2) for layer in mesh.uv_layers]
    groups=weights(obj)
    assert (groups['Head'][loop[np.repeat(mat==1,3)]]==1).all()
    return dict(xyz=xyz,loop=loop,mat=mat,uv=uv,weights=groups,bones=points(arm),
                normals=array(mesh.corner_normals,'vector',3)@np.array(obj.matrix_world.to_quaternion().to_matrix()).T)

def export_normals(file,norms,**options):
    # Blender computes zero fan normals at a few very thin wedges, even
    # after assigning valid custom normals. Restore the matching glTF corner
    # direction in the writer's in-memory float array before deduplication.
    # No installed Blender files or model data are modified by this adapter.
    from io_scene_fbx import export_fbx_bin,parse_fbx
    original=export_fbx_bin.nors_transformed
    corrections=[]
    def transform(*args,**kw):
        result=original(*args,**kw)
        if result.size==norms.size:
            v=result.reshape(-1,3)
            invalid=np.linalg.norm(v,axis=1)<.99
            if invalid.any():
                result=result.copy()
                result.reshape(-1,3)[invalid]=norms[invalid]
                corrections.extend(np.flatnonzero(invalid).tolist())
        return result
    try:
        export_fbx_bin.nors_transformed=transform
        bpy.ops.export_scene.fbx(filepath=str(file),**options)
    finally:
        export_fbx_bin.nors_transformed=original
    doc,version=parse_fbx.parse(str(file))
    top={q.id:q for q in doc.elems}
    settings=next(q for q in top[b'GlobalSettings'].elems if q.id==b'Properties70')
    fields={p.props[0].decode():p.props[-1] for p in settings.elems}
    assert fields['UpAxis']==2 and fields['UpAxisSign']==1 and fields['UnitScaleFactor']==1.
    geometry=next(q for q in top[b'Objects'].elems if q.id==b'Geometry')
    normals=next(q for q in geometry.elems if q.id==b'LayerElementNormal')
    buf=next(q for q in normals.elems if q.id==b'Normals')
    all_normals=np.asarray(buf.props[0]).reshape(-1,3)
    minimum=float(np.linalg.norm(all_normals,axis=1).min())
    assert minimum>.999
    return dict(version=version,unit_scale=fields['UnitScaleFactor'],restored_corners=len(corrections),
                encoded_normal_min_length=minimum)

def main():
    assert bpy.app.background
    folder=Path(sys.argv[sys.argv.index('--')+1]).resolve() if '--' in sys.argv else HERE/'game'
    source=folder/'Aoi.glb'
    data=Model(source)
    variant=Path(sys.argv[sys.argv.index('--')+2]).resolve() if '--' in sys.argv and len(sys.argv)>sys.argv.index('--')+2 else folder
    variant.mkdir(exist_ok=True,parents=True)
    folder=variant
    for i,mat in enumerate(data.g['materials']):
        texture=mat['pbrMetallicRoughness']['baseColorTexture']
        assert texture.get('texCoord',0)==i
        img=data.g['images'][data.g['textures'][texture['index']]['source']]
        assert img['mimeType']=='image/png'
        (folder/(mat['name']+'.png')).write_bytes(data.view(img['bufferView']))
    reset()
    bpy.ops.import_scene.gltf(filepath=str(source),merge_vertices=False,bone_heuristic='BLENDER',disable_bone_shape=True)
    arm,obj=objects()
    assert np.allclose(arm.matrix_world,np.eye(4)) and np.allclose(obj.matrix_world,np.eye(4))
    arm.name=arm.data.name='Armature'
    obj.name=obj.data.name='Aoi'
    # Bake centimeters and +X character forward into geometry and skeleton.
    # Blender model faces -Y, Z up. +90 degrees around Z maps -Y to +X.
    # glTF importer converts meters when the scene already uses cm. Check
    # the result explicitly so the same asset never receives a double scale.
    expected=float(np.ptp(data.vertices(0,'POSITION')[:,1]))*100
    scale=expected/float(np.ptp(bounds(obj)[:,2]))
    assert abs(scale-1)<1.e-5 or abs(scale-100)<1.e-3
    scale=round(scale)
    basis=Matrix(((0,-scale,0,0),(scale,0,0,0),(0,0,scale,0),(0,0,0,1)))
    mesh=obj.data
    arm.data.transform(basis)
    mesh.transform(basis)
    bpy.context.view_layer.update()
    for bone in arm.pose.bones:
        bone.matrix_basis=Matrix.Identity(4)
    arm.update_tag()
    bpy.context.view_layer.update()
    positions=np.vstack([data.vertices(i,'POSITION')[data.triangles(i).ravel()] for i in (0,1)])
    loops=array(mesh.loops,'vertex_index',1,'i4')
    assert np.max(np.abs(positions[:,[2,0,1]]*100-bounds(obj)[loops]))<1e-4
    norms=np.vstack([data.vertices(i,'NORMAL')[data.triangles(i).ravel()] for i in (0,1)])[:,[2,0,1]]
    mesh.normals_split_custom_set(norms.tolist())
    mesh.uv_layers[0].name='UV0'
    mesh.uv_layers[1].name='UV1'
    mesh.uv_layers.active_index=0
    # Only material slots are stored; UE material graphs choose UV0 and UV1.
    # Do not let the FBX importer assume UV0 for the AutoFace texture.
    for m in mesh.materials:
        m.node_tree.nodes.clear()
        m.diffuse_color=(.8,.8,.8,1.)
    bpy.context.view_layer.update()
    before=capture(arm,obj)
    pre_motion=bounds(obj.evaluated_get(bpy.context.evaluated_depsgraph_get()))-before['xyz']
    print('Before skinning neutral error',np.abs(pre_motion).max(),arm.pose.bones['Root'].matrix_basis)
    assert np.abs(pre_motion).max()<.001
    print('corner normals below unit before write',int((np.linalg.norm(before['normals'],axis=1)<.99).sum()))
    file=folder/'Aoi.fbx'
    encoded=export_normals(file,norms,check_existing=False,global_scale=1.,
        apply_unit_scale=True,apply_scale_options='FBX_SCALE_NONE',axis_forward='Y',axis_up='Z',
        use_space_transform=True,bake_space_transform=False,object_types={'ARMATURE','MESH'},
        use_mesh_modifiers=False,use_triangles=False,mesh_smooth_type='FACE',use_tspace=False,
        add_leaf_bones=False,primary_bone_axis='Y',secondary_bone_axis='X',
        armature_nodetype='NULL',use_armature_deform_only=False,bake_anim=False,
        path_mode='STRIP',embed_textures=False)
    print('FBX_WRITTEN',file,file.stat().st_size,flush=True)
    reset()
    bpy.ops.import_scene.fbx(filepath=str(file),use_anim=False,use_image_search=False,use_custom_normals=True)
    arm,obj=objects()
    after=capture(arm,obj)
    xyz=after['xyz']
    motion=bounds(obj.evaluated_get(bpy.context.evaluated_depsgraph_get()))-xyz
    print('After skinning neutral error',np.abs(motion).max(),arm.pose.bones['Root'].matrix_basis)
    assert np.abs(motion).max()<.001
    print('BACK',np.ptp(xyz,axis=0),obj.matrix_world,arm.matrix_world,flush=True)
    assert np.array_equal(before['mat'],after['mat'])
    assert np.array_equal(before['loop'],after['loop'])
    def error(a,b):return float(np.max(abs(a-b)))
    xyz_error=error(before['xyz'],xyz)
    uv_errors=[error(a,b) for a,b in zip(before['uv'],after['uv'])]
    weight_error=max(error(v,after['weights'][k]) for k,v in before['weights'].items())
    joint_error=max(error(v,after['bones'][k]) for k,v in before['bones'].items())
    normal_cos=(before['normals']*after['normals']).sum(1)
    print('errors',xyz_error,uv_errors,weight_error,joint_error,np.quantile(normal_cos,[0,.01,.5]),flush=True)
    assert xyz_error<2.e-4 and max(uv_errors)<2.e-6 and weight_error<1.e-5 and joint_error<1.e-3
    bones=after['bones']
    assert bones['hand.L'][1]>bones['hand.R'][1] and bones['toe.L'][0]>bones['foot.L'][0]
    assert abs(float(np.ptp(xyz[:,2]))-expected)<.001
    report=dict(blender=bpy.app.version_string,glb_sha256=data.hash,fbx_bytes=file.stat().st_size,fbx=encoded,
        reference_pose='relaxed A, unchanged',front='+X',up='+Z',character_left='+Y (RH FBX file)',
        dimensions_cm=np.ptp(xyz,axis=0).tolist(),bones={k:v.tolist() for k,v in bones.items()},
        layers=[l.name for l in obj.data.uv_layers],faces_per_material=np.bincount(after['mat']).tolist(),
        roundtrip=dict(max_position_cm=xyz_error,max_uv_by_channel=uv_errors,max_weight=weight_error,
          max_neutral_skinned_cm=float(np.abs(motion).max()),
          max_joint_cm=joint_error,normal_dot_quantiles=np.quantile(normal_cos,[0,.01,.5]).tolist()))
    # Evaluate actual Blender skinned motion after a fresh FBX import.
    for name,axis,deg in [('Head',(0,1,0),12),('forearm.L',(1,0,0),18),
                          ('upper_arm.R',(0,0,1),12),('hand.R',(1,0,0),12),('shin.L',(1,0,0),20)]:
        pb=arm.pose.bones[name]
        pb.rotation_mode='QUATERNION'
        pb.rotation_quaternion=Quaternion(axis,math.radians(deg))
    bpy.context.view_layer.update()
    posed=bounds(obj.evaluated_get(bpy.context.evaluated_depsgraph_get()))
    assert np.isfinite(posed).all()
    move=np.linalg.norm(posed-xyz,axis=1)
    moved={k:float(np.max(move[v>.5])) for k,v in after['weights'].items() if (v>.5).any()}
    assert all(moved[name]>.1 for name in ('Head','forearm.L','upper_arm.R','hand.R','shin.L'))
    # Smooth skinning need not leave any point 100% assigned to Spine.
    # Test the dominant region, excluding every vertex affected by posed bones
    # and their descendants. This checks stationary points on any fresh fit.
    affected={'Head','forearm.L','upper_arm.R','hand.R','shin.L'}
    moving={b.name for b in arm.data.bones if b.name in affected or any(p.name in affected for p in b.parent_recursive)}
    total=sum(w for name,w in after['weights'].items() if name in moving)
    stable={n:(after['weights'][n]>.5)&(total==0) for n in ('Hips','Spine','foot.R')}
    assert all(np.any(sel) for sel in stable.values())
    stationary={n:float(np.max(move[sel])) for n,sel in stable.items()}
    report['stationary_samples']={n:int(sel.sum()) for n,sel in stable.items()}
    print('stationary dominant regions',stationary)
    assert max(stationary.values())<.001
    report['stationary_max_cm']=stationary
    report['pose_motion_max_cm']=moved
    (folder/'ue.json').write_text(json.dumps(report,indent=2,ensure_ascii=False),encoding='utf8')
    print('PASS FBX round trip and posed mesh')
if __name__=='__main__':main()

