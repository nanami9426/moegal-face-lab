"""Keep the supplied glTF attributes. Add a local face UV and partition diagnostic material."""
import numpy as np,cv2,copy
from pathlib import Path
import pygltflib as gl
from project import save,xy,dump,read,Scene
from segment import NAMES,RGB,colorize

def statistics(ref,test):
    z={}
    for i,name in enumerate(NAMES[1:],1):
        a=ref==i;b=test==i
        z[name]=dict(reference=int(a.sum()),reprojected=int(b.sum()),iou=float((a&b).sum()/max(1,(a|b).sum())))
    return z

def transfer(s,labels,buf):
    # All front samples on the isolated component vote in the unmodified glTF atlas.
    # No expansion across island boundaries. Disconnected fringe is not eligible to vote.
    pts=buf[buf[:,:,3]>=0]
    ids=labels[buf[:,:,3]>=0].astype('i8')
    x=np.floor(pts[:,0]*s.w).astype('i8')%s.w
    y=np.floor(pts[:,1]*s.h).astype('i8')%s.h
    texels,inv=np.unique(x+y*s.w,return_inverse=True)
    votes=np.bincount(inv*len(NAMES)+ids,minlength=len(texels)*len(NAMES)).reshape(-1,len(NAMES))
    atlas=np.zeros((s.h,s.w),'u1')
    atlas.ravel()[texels]=votes.argmax(1)
    return atlas

def write_glb(s,out,f,patch,diagnostic,side_im):
    # Split the index stream only. Attribute values and the original JPEGs stay byte-identical.
    g=copy.deepcopy(s.asset);m=g.meshes[0];base=m.primitives[0];body=g.accessors[base.indices]
    bv=g.bufferViews[body.bufferView]
    assert body.componentType==5125 and not body.byteOffset and not bv.byteStride and bv.byteLength==s.tri.nbytes
    raw=bytearray(s.bin)
    # Some Tripo exports contain unused zero normal placeholders. Patch only unused entries.
    norm=g.accessors[base.attributes.NORMAL]
    normalview=g.bufferViews[norm.bufferView]
    assert not normalview.byteStride and norm.componentType==5126
    start_n=(normalview.byteOffset or 0)+(norm.byteOffset or 0)
    normals=np.frombuffer(raw,'<f4',norm.count*3,start_n).reshape(-1,3)
    bad=np.flatnonzero(np.linalg.norm(normals,axis=1)<1.e-6)
    if len(bad):
        assert not np.isin(bad,s.tri).any(), 'Referenced normals require an explicit repair step'
        normals[bad]=(0,1,0)
    del normals
    def append(data,target=None):
        raw.extend(bytes(-len(raw)%4))
        i=len(g.bufferViews)
        g.bufferViews.append(gl.BufferView(buffer=0,byteOffset=len(raw),byteLength=len(data),target=target))
        raw.extend(data)
        return i
    # Share all the original indexed attributes across primitives.
    a=s.tri[~patch];b=s.tri[patch]
    start=bv.byteOffset or 0
    raw[start:start+a.nbytes]=a.tobytes()
    raw[start+a.nbytes:start+s.tri.nbytes]=b.tobytes()
    face=copy.deepcopy(base);m.primitives.append(face)
    idx=copy.deepcopy(body);face.indices=len(g.accessors)
    g.accessors.append(idx)
    for item,arr,offset in [(body,a,0),(idx,b,a.nbytes)]:
        item.byteOffset=offset;item.count=arr.size;item.min=[int(arr.min())];item.max=[int(arr.max())]
    stable=np.zeros((len(s.pos),2),'f4')
    live=np.unique(b)
    stable[live]=(xy(s.pos[live],f)+.5)/f['size']
    assert stable[live].min()>=0 and stable[live].max()<=1
    face.attributes.TEXCOORD_1=len(g.accessors)
    g.accessors.append(gl.Accessor(bufferView=append(stable.tobytes(),34962),componentType=5126,count=len(stable),type='VEC2'))
    ok,payload=cv2.imencode('.png',diagnostic);assert ok
    imid=len(g.images)
    g.images.append(gl.Image(name='AutoFace_Inspection',mimeType='image/png',bufferView=append(payload.tobytes())))
    tid=len(g.textures)
    g.textures.append(gl.Texture(source=imid))
    mat=copy.deepcopy(g.materials[base.material])
    mat.name='AutoFace | Inspection';mat.pbrMetallicRoughness.baseColorTexture=gl.TextureInfo(index=tid,texCoord=1)
    face.material=len(g.materials)
    g.materials.append(mat)
    g.extensionsUsed=list(g.extensionsUsed or [])+['KHR_materials_variants']
    g.extensions['KHR_materials_variants']={'variants':[{'name':'Original'}]}
    face.extensions['KHR_materials_variants']={'mappings':[{'material':base.material,'variants':[0]}]}
    if side_im is not None:
        ok,payload=cv2.imencode('.png',side_im);assert ok
        orig=base.material
        g.images.append(gl.Image(name='Side_Inspection',mimeType='image/png',bufferView=append(payload.tobytes())))
        g.textures.append(gl.Texture(source=len(g.images)-1))
        side=copy.deepcopy(g.materials[orig]);side.name='Body | Side coverage'
        side.pbrMetallicRoughness.baseColorTexture=gl.TextureInfo(index=len(g.textures)-1,texCoord=0)
        base.material=len(g.materials);g.materials.append(side)
        base.extensions['KHR_materials_variants']={'mappings':[{'material':orig,'variants':[0]}]}
    g.buffers[0].byteLength=len(raw);g.set_binary_blob(bytes(raw))
    outpath=out/'Regions.glb'
    g.save_binary(str(outpath))
    # Check both index streams, all original attributes and images after serializing.
    back=gl.GLTF2.load_binary(str(outpath));blob=back.binary_blob()
    for i,(v0,v1) in enumerate(zip(s.asset.bufferViews[1:],back.bufferViews[1:]),1):
        if i==norm.bufferView:
            expected=np.frombuffer(s.bin,'<f4',norm.count*3,start_n).reshape(-1,3).copy()
            expected[bad]=(0,1,0)
            assert blob[v1.byteOffset:v1.byteOffset+v1.byteLength]==expected.tobytes()
        else:
            assert blob[v1.byteOffset:v1.byteOffset+v1.byteLength]==s.bin[v0.byteOffset:v0.byteOffset+v0.byteLength]
    def unpack(i,dt,n):
        acc=back.accessors[i];off=(back.bufferViews[acc.bufferView].byteOffset or 0)+(acc.byteOffset or 0)
        return np.frombuffer(blob,dt,acc.count*n,off).reshape(-1,n)
    pa,pb=back.meshes[0].primitives
    assert np.array_equal(unpack(pa.indices,'<u4',1).reshape(-1,3),a)
    assert np.array_equal(unpack(pb.indices,'<u4',1).reshape(-1,3),b)
    uv=unpack(pb.attributes.TEXCOORD_1,'<f4',2)
    assert np.array_equal(uv,stable)
    return dict(base_triangles=len(a),face_triangles=len(b),original_vertices=len(s.pos),original_triangles=len(s.tri),
                restored_index_order_checked=True,positions_uv0_and_source_images_byte_identical=True,
                unused_zero_normals_fixed=bad,all_referenced_normals_unchanged=True),uv,b
def bake(s,f,front,buf,labels,im,occ,out,idx):
    primary=out/'UV0';secondary=out/'UV1'
    for d in [primary,secondary]:d.mkdir(exist_ok=True)
    from side import extend
    atlas=transfer(s,labels,buf)
    tids=buf[:,:,3].astype('i4')
    patch=np.zeros(len(s.tri),bool)
    patch[tids[labels>0]]=True
    save(primary/'FrontOnly.png',atlas)
    added,side=extend(s,f,atlas,out,idx,patch)
    side_im=None
    if added.any():
        side_im=s.tex.copy()
        extra=added>0
        atlas[extra]=added[extra]
        side_im[extra]=np.uint8(.14*side_im[extra]+.86*RGB[added[extra]][:,::-1])
    for folder,m in [(primary,atlas),(secondary,labels)]:
        save(folder/'IDs.png',m);save(folder/'Color.png',colorize(m))
        for i,k in enumerate(NAMES[1:],1):save(folder/(k+'.png'),np.uint8(m==i)*255)
    dump(out/'legend.json',{i:dict(part=v,rgb=RGB[i],uv0_texels=int((atlas==i).sum()),uv1_texels=int((labels==i).sum())) for i,v in enumerate(NAMES)})
    repro,_=s.render(f,np.repeat(atlas[:,:,None],3,2),nearest=True)
    r=repro[:,:,0];r[r>=len(NAMES)]=0
    save(out/'reproject.png',colorize(r))
    visible=labels.copy();visible[occ]=0
    metrics=statistics(visible,r)
    # Labels and IDs remain separate. This texture is only for a human-readable 3D proof.
    alpha=np.where(labels==0,0,np.where(labels==1,.32,.86)).astype('f4')[:,:,None]
    diag=np.clip(im*(1-alpha)+colorize(labels)*alpha,0,255).astype('u1')
    save(secondary/'Inspection.png',diag)
    data,uv1,facebuf=write_glb(s,out,f,patch,diag,side_im)
    data['side_supplement']=side
    np.savez_compressed(out/'original_triangles.npz',face_indices=np.flatnonzero(patch).astype('u4'))
    # Re-evaluate the actual face-only primitive against the full z-buffer.
    vertex,ibo=s.buf,s.ibo
    s.buf=s.ctx.buffer(np.column_stack([s.pos,uv1]).astype('f4'))
    s.ibo=s.ctx.buffer(facebuf)
    replay,meta=s.render(f,np.repeat(labels[:,:,None],3,axis=2),nearest=True)
    s.buf.release();s.ibo.release();s.buf,s.ibo=vertex,ibo
    id1=np.where((meta[:,:,3]>=0)&(front[:,:,2]-meta[:,:,2]<f['span']*.0002),replay[:,:,0],0).astype('u1')
    save(out/'uv1_reproject.png',colorize(id1))
    for yaw in [-45,0,45]:
        orig,base=s.render(f,angle=yaw)
        s.buf=s.ctx.buffer(np.column_stack([s.pos,uv1]).astype('f4'))
        s.ibo=s.ctx.buffer(facebuf)
        painted,rep=s.render(f,diag,angle=yaw)
        s.buf.release();s.ibo.release();s.buf,s.ibo=vertex,ibo
        visible_patch=(rep[:,:,3]>=0)&(base[:,:,2]-rep[:,:,2]<f['span']*.0002)
        save(out/('raw_%d.png'%yaw),orig)
        if side_im is not None: orig,_=s.render(f,side_im,angle=yaw)
        orig[visible_patch]=painted[visible_patch]
        save(out/('inspection_%d.png'%yaw),orig)
    data.update(uv0_nearest=metrics,uv1_front=statistics(visible,id1))
    dump(out/'projection.json',data)
    return data

if __name__=='__main__':
    import sys
    o=Path(sys.argv[2]);s=Scene(sys.argv[1])
    bake(s,read(o/'frame.json'),np.load(o/'debug.npy'),np.load(o/'nobangs.npy'),cv2.imread(str(o/'labels.png'),0),
         cv2.imread(str(o/'exposed.png')),cv2.imread(str(o/'occlusion.png'),0)>0,o,np.load(o/'idx.npy'))
