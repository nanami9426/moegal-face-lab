"""Headless Blender 5.2. Preserve GLB skinned geometry and relative morphs in FBX.
blender -b --factory-startup --disable-autoexec --python-exit-code 1 -P convert.py -- input.glb fresh_folder
"""
from pathlib import Path
import sys,struct,json,math,hashlib,re
import bpy
import numpy as np
from mathutils import Matrix,Quaternion
sys.dont_write_bytecode=True

def require(condition,why):
    if not condition:raise ValueError(why)

def sha(b):return hashlib.sha256(b).hexdigest()
def error(a,b):return float(np.max(abs(a-b),initial=0.))
def mag(x):return np.linalg.norm(x,axis=-1)
def textname(prop):return prop.split(b'\0',1)[0].decode('utf8')
def axis(v):return v[:,[2,0,1]].astype('f8')

class Model:
    def __init__(self,path):
        b=path.read_bytes()
        magic,version,size,n,kind=struct.unpack_from('<4sIII4s',b)
        require(magic==b'glTF' and version==2 and size==len(b) and kind==b'JSON','Invalid GLB')
        self.g=json.loads(b[20:20+n])
        self.raw=memoryview(b)[28+n:]
        self.hash=sha(b)
        self.mesh,=self.g['meshes']
        self.prims=self.mesh['primitives']
        self.slots=list(dict.fromkeys(p['material'] for p in self.prims))
        self.materials=[self.g['materials'][i]['name'] for i in self.slots]
        require(self.materials[:2]==['AutoBody','AutoFace'],'Expected game mesh materials')
        require(len(set(self.materials))==len(self.materials),'Material names must be unique')
        self.names=self.mesh.get('extras',{}).get('targetNames',[])
        require(len(self.names)==len(set(self.names)) and 'Basis' not in self.names,'Duplicate shape name')
        for p in self.prims:
            require(p.get('mode',4)==4 and len(p.get('targets',[]))==len(self.names),'Inconsistent targets or non-triangle primitive')
            require(not any(set(t)-{'POSITION','NORMAL'} for t in p.get('targets',[])),'Unsupported morph attribute')
        for obj in [self.mesh]+[n for n in self.g['nodes'] if 'mesh' in n]:
            require(not any(obj.get('weights',[])),'Use neutral default morph weights')
        require(not self.g.get('animations'),'Expected a static game asset with morph channels, no animation clips')
        self.ts=[self.attr(p['indices']).ravel() for p in self.prims]
    def view(self,i):
        v=self.g['bufferViews'][i]
        offset=v.get('byteOffset',0)
        require(v.get('buffer',0)==0,'External buffer not supported')
        return self.raw[offset:offset+v['byteLength']]
    def block(self,a,n,k,typ):
        dt=np.dtype({5121:'u1',5123:'<u2',5125:'<u4',5126:'<f4'}[typ])
        vi=a['bufferView']
        stride=self.g['bufferViews'][vi].get('byteStride',k*dt.itemsize)
        return np.ndarray((n,k),dt,buffer=self.view(vi),offset=a.get('byteOffset',0),strides=(stride,dt.itemsize))
    def attr(self,i):
        a=self.g['accessors'][i]
        typ=a['componentType']
        n=a['count']
        k={'SCALAR':1,'VEC2':2,'VEC3':3,'VEC4':4,'MAT4':16}[a['type']]
        out=self.block(a,n,k,typ) if 'bufferView' in a else np.zeros((n,k),'f4')
        if 'sparse' in a:
            s=a['sparse']
            ids=self.block(s['indices'],s['count'],1,s['indices']['componentType']).ravel()
            out=out.copy()
            out[ids]=self.block(s['values'],s['count'],k,typ)
        return out
    def vertices(self,i,semantic):
        return self.attr(self.prims[i]['attributes'][semantic])
    def corners(self,semantic):
        return np.vstack([self.vertices(i,semantic)[t] for i,t in enumerate(self.ts)])
    def bind(self,mesh,loops):
        self.maps=[]
        offset=0
        for t in self.ts:
            dst=loops[offset:offset+len(t)]
            offset+=len(t)
            present,first=np.unique(dst,return_index=True)
            self.maps.append((present,t[first]))
        require(sum(len(ids) for ids,_ in self.maps)==len(mesh.vertices),'Blender merged or omitted vertices')
        self.nverts=len(mesh.vertices)
    def morph(self,index):
        out=np.zeros((self.nverts,6),dtype='f8')
        for p,(dst,src) in zip(self.prims,self.maps):
            target=p['targets'][index]
            if 'POSITION' in target:out[dst,:3]=axis(self.attr(target['POSITION'])[src])*100.
            if 'NORMAL' in target:out[dst,3:]=axis(self.attr(target['NORMAL'])[src])
        require(np.isfinite(out).all(),'Nonfinite target')
        mask=np.any(out!=0.,axis=1)
        ids=np.flatnonzero(mask).astype('i4')
        if not len(ids):ids=np.zeros(1,'i4')
        return ids,np.ascontiguousarray(out[ids,:3]),np.ascontiguousarray(out[ids,3:])

def textures(data,folder):
    records=[]
    names=set()
    for k in data.slots:
        mat=data.g['materials'][k]
        pbr=mat.get('pbrMetallicRoughness',{})
        stem=re.sub(r'[^a-zA-Z0-9_.-]','_',mat['name']).strip('.')
        require(bool(stem),'Empty material name')
        roles=[('BaseColor','',pbr.get('baseColorTexture')),('Normal','_Normal',mat.get('normalTexture')),
               ('MetallicRoughness','_MetallicRoughness',pbr.get('metallicRoughnessTexture')),
               ('Occlusion','_Occlusion',mat.get('occlusionTexture')),('Emissive','_Emissive',mat.get('emissiveTexture'))]
        for role,suffix,channel in roles:
            if channel is None:continue
            img=data.g['images'][data.g['textures'][channel['index']]['source']]
            ext={'image/png':'.png','image/jpeg':'.jpg'}[img['mimeType']]
            file=folder/(stem+suffix+ext)
            require(file.name.casefold() not in names,'Conflicting output name')
            names.add(file.name.casefold())
            raw=data.view(img['bufferView'])
            file.write_bytes(raw)
            records.append(dict(material=mat['name'],role=role,texCoord=channel.get('texCoord',0),
                                filename=file.name,sha256=sha(raw)))
    return records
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
    assert [m.name for m in mesh.materials][:2]==['AutoBody','AutoFace']
    uv=[array(layer.data,'uv',2) for layer in mesh.uv_layers]
    groups=weights(obj)
    assert (groups['Head'][loop[np.repeat(mat==1,3)]]==1).all()
    return dict(xyz=xyz,loop=loop,mat=mat,uv=uv,weights=groups,bones=points(arm),
                normals=array(mesh.corner_normals,'vector',3)@np.array(obj.matrix_world.to_quaternion().to_matrix()).T)


def verify_shapes(data,mesh,stage):
    keys=list(mesh.shape_keys.key_blocks) if mesh.shape_keys else []
    require([k.name for k in keys[1:]]==data.names,stage+' shape names or order mismatch: '+str([k.name for k in keys]))
    checks={}
    if not data.names:return checks
    base=array(keys[0].points,'co',3).astype(float)
    require(error(base,array(mesh.vertices,'co',3))<2e-4,stage+' basis mismatch')
    for index,name in enumerate(data.names):
        k=keys[index+1]
        require(k.relative_key==keys[0] and abs(k.value)<1e-6,'Morph neutral state '+name)
        ids,delta,norms=data.morph(index)
        actual=array(k.points,'co',3).astype(float)-base
        observed=mag(actual)
        expected=mag(delta)
        actual[ids]-=delta
        e=mag(actual)
        checks[name]=dict(source_moving_vertices=int((expected>0).sum()),source_normal_deltas=int((mag(norms)>0).sum()),
            max_expected_cm=float(expected.max()),max_observed_cm=float(observed.max()),max_delta_error_cm=float(e.max()),
            observed_moving_vertices=int((observed>0).sum()))
        require(e.max()<1.e-4,stage+' shape mismatch '+name+' '+str(e.max()))
        if expected.max()>1.e-4:require(observed.max()>0,stage+' lost shape '+name)
    return checks

def export(file,data,norms):
    # Only in this disposable Blender process. Keep unrounded source corner
    # normals and source deltas even for small GLB shapes. Blender would
    # otherwise derive per-key normals from the triangulated geometry.
    from io_scene_fbx import export_fbx_bin as module
    old_normal=module.nors_transformed
    old_shapes=module.fbx_data_mesh_shapes_elements
    old_array=module.elem_data_single_float64_array
    def transform(*args,**kw):
        result=old_normal(*args,**kw)
        if result.size==norms.size:
            return np.ascontiguousarray(norms.reshape(result.shape),dtype=result.dtype)
        return result
    def write_shapes(root,me_obj,me,scene_data,*args,**kw):
        if me not in scene_data.data_deformers_shape:
            return old_shapes(root,me_obj,me,scene_data,*args,**kw)
        _,_,shapes=scene_data.data_deformers_shape[me]
        original_normals={}
        for shape,part in list(shapes.items()):
            idx=data.names.index(shape.name)
            ids,dn,nn=data.morph(idx)
            shapes[shape]=(part[0],part[1],dn,nn.copy(),ids)
            original_normals[id(shapes[shape][3])]=nn
        def array_adapter(node,k,values):
            # The exporter inserts a small nonzero X normal in zero-delta
            # shapes for Unity. UE gets zero where the glTF has no delta.
            if k==b'Normals' and node.id==b'Geometry':
                values=original_normals[id(values)]
            return old_array(node,k,values)
        try:
            module.elem_data_single_float64_array=array_adapter
            return old_shapes(root,me_obj,me,scene_data,*args,**kw)
        finally:module.elem_data_single_float64_array=old_array
    try:
        module.nors_transformed=transform
        module.fbx_data_mesh_shapes_elements=write_shapes
        bpy.ops.export_scene.fbx(filepath=str(file),check_existing=False,global_scale=1.,
            apply_unit_scale=True,apply_scale_options='FBX_SCALE_NONE',axis_forward='Y',axis_up='Z',
            use_space_transform=True,bake_space_transform=False,object_types={'ARMATURE','MESH'},
            use_mesh_modifiers=False,use_triangles=False,mesh_smooth_type='FACE',use_tspace=False,
            add_leaf_bones=False,primary_bone_axis='Y',secondary_bone_axis='X',
            armature_nodetype='NULL',use_armature_deform_only=False,bake_anim=False,
            path_mode='STRIP',embed_textures=False)
    finally:
        module.nors_transformed=old_normal
        module.fbx_data_mesh_shapes_elements=old_shapes
        module.elem_data_single_float64_array=old_array

def binary_check(file,data,norms,base):
    from io_scene_fbx import parse_fbx
    doc,version=parse_fbx.parse(str(file))
    pick=lambda obj,k:next(e for e in obj.elems if e.id==k)
    prop=lambda obj,k:pick(obj,k).props[0]
    settings=pick(pick(doc,b'GlobalSettings'),b'Properties70')
    fields={p.props[0].decode():p.props[-1] for p in settings.elems}
    require(fields['UpAxis']==2 and fields['UpAxisSign']==1 and fields['UnitScaleFactor']==1.,'FBX axes/units')
    objects=pick(doc,b'Objects').elems
    def lookup(kind,typ):return [o for o in objects if o.id==kind and o.props[2]==typ]
    geom,=lookup(b'Geometry',b'Mesh')
    pos=np.asarray(prop(geom,b'Vertices')).reshape(-1,3)
    require(error(pos,base)<1e-4,'Encoded vertex order')
    layer=pick(geom,b'LayerElementNormal')
    directions=np.asarray(prop(layer,b'Normals')).reshape(-1,3)
    if prop(layer,b'ReferenceInformationType')==b'IndexToDirect':
        directions=directions[np.asarray(prop(layer,b'NormalsIndex'))]
    if prop(layer,b'MappingInformationType')==b'ByVertice':
        loop=np.asarray(prop(geom,b'PolygonVertexIndex')).copy()
        loop[loop<0]^=-1
        directions=directions[loop]
    normal_err=error(directions,norms)
    require(normal_err<1e-5 and np.min(mag(directions))>.999,'FBX original normals error '+str(normal_err))
    channels=lookup(b'Deformer',b'BlendShapeChannel')
    shapes=lookup(b'Geometry',b'Shape')
    require([textname(s.props[1]) for s in shapes]==data.names and [textname(c.props[1]) for c in channels]==data.names,'Encoded keys do not match input')
    conn={(c.props[1],c.props[2]) for c in pick(doc,b'Connections').elems if c.props[0]==b'OO'}
    if data.names:
        group,=lookup(b'Deformer',b'BlendShape')
        require((group.props[0],geom.props[0]) in conn,'Unconnected blendshape')
    checks={}
    for j,(shape,channel) in enumerate(zip(shapes,channels)):
        ids,expected,n=data.morph(j)
        require((shape.props[0],channel.props[0]) in conn and (channel.props[0],group.props[0]) in conn,'Unconnected shape')
        require(np.array_equal(ids,np.asarray(prop(shape,b'Indexes'))),'Wrong shape vertex indices')
        v=np.asarray(prop(shape,b'Vertices')).reshape(-1,3)
        normals=np.asarray(prop(shape,b'Normals')).reshape(-1,3)
        dx=error(expected,v)
        dn=error(n,normals)
        require(dx<1e-8 and dn<1e-8,'Encoded shape mismatch')
        require(float(prop(channel,b'DeformPercent'))==0.,'Non-neutral shape')
        checks[data.names[j]]=dict(entries=len(ids),max_delta_error_cm=dx,max_normal_delta_error=dn)
    return dict(version=version,unit_scale=fields['UnitScaleFactor'],max_base_normal_error=normal_err,
                encoded_normal_min_length=float(mag(directions).min()),morphs=checks)

def check_source(data,arm,state):
    # Compare source channels explicitly. A roundtrip alone would not detect
    # a wrong UV interpretation on the initial glTF import.
    g=data.g
    joints=g['skins'][0]['joints']
    names=[g['nodes'][j]['name'] for j in joints]
    require(set(names)==set(state['bones']),'Bone names lost on glTF import')
    mapping={j:g['nodes'][j]['name'] for j in joints}
    parents={mapping[k]:mapping[j] for j in joints for k in g['nodes'][j].get('children',[]) if k in mapping}
    actual={b.name:b.parent.name for b in arm.data.bones if b.parent}
    require(parents==actual,'Bone hierarchy changed')
    uv_errors=[0.,0.]
    weight_error=0.
    offset=0
    for i,(p,t,(dst,src)) in enumerate(zip(data.prims,data.ts,data.maps)):
        slot=data.slots.index(p['material'])
        require(np.all(state['mat'][offset//3:(offset+len(t))//3]==slot),'Material assignment')
        for k in range(2):
            semantic='TEXCOORD_'+str(k)
            if semantic not in p['attributes']:continue
            uv=data.vertices(i,semantic)[t].astype(float)
            uv[:,1]=1.-uv[:,1]
            uv_errors[k]=max(uv_errors[k],error(state['uv'][k][offset:offset+len(t)],uv))
        vertex_ids=data.vertices(i,'JOINTS_0')[src]
        weights=data.vertices(i,'WEIGHTS_0')[src]
        if np.issubdtype(weights.dtype,np.integer):
            weights=weights.astype(float)/np.iinfo(weights.dtype).max
        w=np.zeros((len(src),len(names)),dtype='f4')
        np.add.at(w,(np.arange(len(src))[:,None],vertex_ids),weights)
        for j,name in enumerate(names):
            assigned=state['weights'].get(name)
            weight_error=max(weight_error,error(w[:,j],assigned[dst] if assigned is not None else 0.))
        offset+=len(t)
    require(max(uv_errors)<2.e-6 and weight_error<1e-5,'GLB UV or skin data changed')
    return dict(max_glb_uv_error=uv_errors,max_glb_weight_error=weight_error,bone_parents=actual)

def check_motion(data,obj,arm,weights,posed,checks):
    # Evaluate one live channel at a time after fresh import, with a head turn
    # and bent limbs. Compare with the analytically skinned glTF vector field.
    if not data.names:return
    factors={}
    for name in weights:
        b=arm.pose.bones[name]
        factors[name]=np.array((arm.matrix_world@b.matrix@b.bone.matrix_local.inverted()@arm.matrix_world.inverted()).to_3x3())
    for index,name in enumerate(data.names):
        key=obj.data.shape_keys.key_blocks[name]
        key.value=1.
        bpy.context.view_layer.update()
        result=bounds(obj.evaluated_get(bpy.context.evaluated_depsgraph_get()))-posed
        actual=float(mag(result).max())
        key.value=0.
        ids,delta,_=data.morph(index)
        predicted=np.zeros_like(delta)
        for n,w in weights.items():
            if w[ids].any():predicted+=(delta@factors[n].T)*w[ids,None]
        result[ids]-=predicted
        deviation=float(mag(result).max())
        require(deviation<.001,'Evaluated pose and morph mismatch: '+name+' '+str(deviation))
        if mag(predicted).max()>.0002:require(actual>0.,'Inactive pose channel '+name)
        checks[name].update(posed_max_expected_cm=float(mag(predicted).max()),posed_max_actual_cm=actual,
                            posed_max_delta_error_cm=deviation)
    bpy.context.view_layer.update()

def main():
    require(bpy.app.background,'Headless task only')
    source,folder=[Path(arg).resolve() for arg in sys.argv[sys.argv.index('--')+1:]]
    require(not folder.exists() or not any(folder.iterdir()),'Use a fresh output directory')
    data=Model(source)
    folder.mkdir(parents=True,exist_ok=True)
    extracts=textures(data,folder)
    reset()
    result=bpy.ops.import_scene.gltf(filepath=str(source),merge_vertices=False,bone_heuristic='BLENDER',disable_bone_shape=True)
    require('FINISHED' in result,'GLB import failed')
    arm,obj=objects()
    require(np.allclose(arm.matrix_world,np.eye(4)) and np.allclose(obj.matrix_world,np.eye(4)),'Unsupported transforms')
    arm.name=arm.data.name='Armature'
    obj.name=obj.data.name='Aoi'
    mesh=obj.data
    positions=axis(data.corners('POSITION'))*100.
    expected=float(np.ptp(positions[:,2]))
    scale=expected/float(np.ptp(bounds(obj)[:,2]))
    require(abs(scale-1.)<1.e-5 or abs(scale-100)<1.e-3,'Incorrect scale')
    scale=round(scale)
    basis=Matrix(((0,-scale,0,0),(scale,0,0,0),(0,0,scale,0),(0,0,0,1)))
    arm.data.transform(basis)
    mesh.transform(basis,shape_keys=True)
    for bone in arm.pose.bones:bone.matrix_basis=Matrix.Identity(4)
    arm.update_tag()
    bpy.context.view_layer.update()
    loops=array(mesh.loops,'vertex_index',1,'i4')
    require(error(positions,bounds(obj)[loops])<1e-4,'glTF corner order/positions')
    require([m.name for m in mesh.materials]==data.materials,'GLB material names')
    data.bind(mesh,loops)
    require(len(mesh.uv_layers)==2,'Expected two UV maps')
    norms=axis(data.corners('NORMAL'))
    mesh.normals_split_custom_set(norms.tolist())
    mesh.uv_layers[0].name='UV0'
    mesh.uv_layers[1].name='UV1'
    mesh.uv_layers.active_index=0
    # Unreal material graphs choose UVs. FBX slots intentionally stay untextured.
    for m in mesh.materials:
        if m.node_tree:m.node_tree.nodes.clear()
        m.diffuse_color=(.8,.8,.8,1.)
    bpy.context.view_layer.update()
    before=capture(arm,obj)
    source_audit=check_source(data,arm,before)
    original_checks=verify_shapes(data,mesh,'GLB import')
    print('GLB keys',data.names,flush=True)
    pre_motion=bounds(obj.evaluated_get(bpy.context.evaluated_depsgraph_get()))-before['xyz']
    require(np.max(abs(pre_motion))<.001,'GLB neutral skin error')
    file=folder/'Aoi.fbx'
    export(file,data,norms)
    encoded=binary_check(file,data,norms,before['xyz'])
    print('FBX binary check OK',file,flush=True)
    reset()
    bpy.ops.import_scene.fbx(filepath=str(file),use_anim=False,use_image_search=False,use_custom_normals=True)
    arm,obj=objects()
    after=capture(arm,obj)
    require([m.name for m in obj.data.materials]==data.materials,'FBX material names')
    imported_audit=check_source(data,arm,after)
    read_checks=verify_shapes(data,obj.data,'FBX import')
    xyz=after['xyz']
    motion=bounds(obj.evaluated_get(bpy.context.evaluated_depsgraph_get()))-xyz
    print('After skinning neutral error',np.abs(motion).max(),arm.pose.bones['Root'].matrix_basis)
    assert np.abs(motion).max()<.001
    print('BACK',np.ptp(xyz,axis=0),obj.matrix_world,arm.matrix_world,flush=True)
    assert np.array_equal(before['mat'],after['mat'])
    assert np.array_equal(before['loop'],after['loop'])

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
    report.update(fbx_sha256=sha(file.read_bytes()),textures=extracts,slots=data.materials,shape_count=len(data.names),shape_names=data.names,glb_morphs=original_checks,fbx_morphs=read_checks)
    # Evaluate actual Blender skinned motion after a fresh FBX import.
    for name,local_axis,deg in [('Head',(0,1,0),12),('forearm.L',(1,0,0),18),
                          ('upper_arm.R',(0,0,1),12),('hand.R',(1,0,0),12),('shin.L',(1,0,0),20)]:
        pb=arm.pose.bones[name]
        pb.rotation_mode='QUATERNION'
        pb.rotation_quaternion=Quaternion(local_axis,math.radians(deg))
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
    report.update(source_check=source_audit,readback_check=imported_audit)
    check_motion(data,obj,arm,after['weights'],posed,read_checks)
    (folder/'ue.json').write_text(json.dumps(report,indent=2,ensure_ascii=False),encoding='utf8')
    print('PASS FBX round trip and posed mesh')
if __name__=='__main__':main()
