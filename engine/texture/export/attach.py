"""Attach a square partition-aligned RGB face map to the original Tripo GLB.

Uses numpy, cv2 and pygltflib. No Blender, network, GPU or detector model file is
required. Face triangle IDs always refer to the unmodified source index order.
"""
import argparse
import copy
import hashlib
import json
import tempfile
from pathlib import Path

import cv2
import numpy as np
import pygltflib as gl


def require(ok, message):
    if not ok:
        raise ValueError(message)


def digest(payload):
    return hashlib.sha256(payload).hexdigest()


def file_hash(file):
    with file.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def read_json(file):
    return json.loads(file.read_text(encoding="utf-8-sig"))


def view(g, raw, index):
    b = g.bufferViews[index]
    start = b.byteOffset or 0
    require(b.buffer == 0 and not b.byteStride and 0 <= start <= len(raw)-b.byteLength,
            "Expected a packed, in-bounds GLB buffer view")
    return memoryview(raw)[start:start+b.byteLength]


def array(g, raw, index, kind, component):
    a = g.accessors[index]
    require(a.type == kind and a.componentType == component and not a.sparse and not a.normalized,
            f"Unexpected accessor {index}")
    width = {"VEC3": 3, "VEC2": 2, "SCALAR": 1}[kind]
    dtype = {5126: "<f4", 5125: "<u4", 5123: "<u2"}[component]
    data = view(g, raw, a.bufferView)
    return np.frombuffer(data, dtype, count=a.count*width, offset=a.byteOffset or 0).reshape(a.count, width)


def image_bytes(g, raw, idx):
    im = g.images[idx]
    require(im.uri is None and im.bufferView is not None, "Only embedded images are supported")
    return view(g, raw, im.bufferView)


def load_png(path, expected=None):
    payload = path.read_bytes()
    require(payload[:8] == b"\x89PNG\r\n\x1a\n", f"{path.name} must be a PNG")
    a = cv2.imdecode(np.frombuffer(payload, "u1"), cv2.IMREAD_UNCHANGED)
    require(a is not None and a.dtype == np.uint8 and a.ndim == 3 and a.shape[2] in (3,4),
            f"{path.name} must be an 8-bit RGB or opaque RGBA PNG")
    require(a.shape[2] == 3 or np.all(a[:,:,3] == 255), "Flatten transparency before attaching the map")
    h,w = a.shape[:2]
    require((h,w) == expected if expected else h == w, "Face must be square, base must match the source atlas")
    return payload, dict(file=path.name, width=w, height=h, sha256=digest(payload), bytes=len(payload))


def new_view(g, raw, payload, target=None):
    raw.extend(bytes(-len(raw) % 4))
    idx = len(g.bufferViews)
    g.bufferViews.append(gl.BufferView(buffer=0, byteOffset=len(raw), byteLength=len(payload), target=target))
    raw.extend(payload)
    return idx


def add_texture(g, raw, name, payload, sampler):
    image = len(g.images)
    g.images.append(gl.Image(name=name, mimeType="image/png", bufferView=new_view(g,raw,payload)))
    idx = len(g.textures)
    g.textures.append(gl.Texture(name=name, sampler=sampler, source=image))
    return idx


def add_uv1(g, raw, n, live, coords, dense):
    acc = gl.Accessor(name="AutoFace UV1", componentType=5126, count=n, type="VEC2", byteOffset=None)
    if dense:
        uv = np.zeros((n,2),dtype="<f4")
        uv[live] = coords
        acc.bufferView = new_view(g,raw,uv.tobytes(),34962)
        stored = uv.nbytes
    else:
        # glTF 2.0 core sparse storage. Unspecified entries are all zero.
        ids = live.astype("<u2" if live[-1] < 65536 else "<u4")
        acc.sparse = gl.Sparse(count=len(live),
            indices=gl.AccessorSparseIndices(bufferView=new_view(g,raw,ids.tobytes()),
                                              componentType=5123 if ids.itemsize == 2 else 5125),
            values=gl.AccessorSparseValues(bufferView=new_view(g,raw,coords.tobytes())))
        stored = ids.nbytes+coords.nbytes
    g.accessors.append(acc)
    return len(g.accessors)-1, stored


def uv1_readback(g, binary, idx, live):
    acc = g.accessors[idx]
    require(acc.type == "VEC2" and acc.componentType == 5126, "UV1 format changed")
    if acc.sparse:
        s = acc.sparse
        require(acc.bufferView is None and s.count == len(live), "Unexpected sparse UV1 layout")
        dt = {5123:"<u2",5125:"<u4"}[s.indices.componentType]
        ids = np.frombuffer(view(g,binary,s.indices.bufferView),dt)
        require(np.array_equal(ids,live), "Sparse UV1 indices changed")
        return np.frombuffer(view(g,binary,s.values.bufferView),"<f4").reshape(-1,2)
    uv = array(g,binary,idx,"VEC2",5126)
    inactive = np.ones(len(uv),bool)
    inactive[live] = False
    require(not np.any(uv[inactive]), "Unexpected UV1 data outside the patch")
    return uv[live]


def verify(path, original, tri, patch, live, uv, bad, report):
    g = gl.GLTF2.load_binary(str(path))
    raw = g.binary_blob()
    a,b = g.meshes[0].primitives
    old = original.meshes[0].primitives[0]
    for key in ("POSITION","NORMAL","TEXCOORD_0"):
        idx = getattr(old.attributes,key)
        require(getattr(a.attributes,key) == getattr(b.attributes,key) == idx, "Attribute sharing lost")
    require(a.attributes.TEXCOORD_1 is None and b.attributes.TEXCOORD_1 is not None, "UV1 attached to wrong primitive")
    before = original.binary_blob()
    for key,kind in [("POSITION","VEC3"),("TEXCOORD_0","VEC2"),("NORMAL","VEC3")]:
        idx = getattr(old.attributes,key)
        expected = array(original,before,idx,kind,5126)
        if key == "NORMAL":
            expected = expected.copy()
            expected[bad] = (0.,1.,0.)
        actual = array(g,raw,idx,kind,5126)
        require(digest(expected) == digest(actual), key+" changed")
    for p,select in [(a,~patch),(b,patch)]:
        stream = array(g,raw,p.indices,"SCALAR",g.accessors[p.indices].componentType).reshape(-1,3)
        require(np.array_equal(stream,tri[select]), "Triangle or winding mismatch")
    require(g.accessors[b.attributes.TEXCOORD_1].count == original.accessors[old.attributes.POSITION].count,
            "UV1 vertex count changed")
    actual_uv = uv1_readback(g,raw,b.attributes.TEXCOORD_1,live)
    require(np.array_equal(actual_uv,uv), "UV1 changed during serialization")
    images = [digest(image_bytes(g,raw,i)) for i in range(len(g.images))]
    require(images == report["jpeg_sha256"] + [t["sha256"] for t in report["new_maps"]], "Embedded image mismatch")
    body = g.materials[a.material]
    style = g.materials[b.material]
    tex = style.pbrMetallicRoughness.baseColorTexture
    require(style.name=="AutoFace" and tex.texCoord==1 and g.textures[tex.index].source==3 and
            style.normalTexture is None and style.pbrMetallicRoughness.metallicRoughnessTexture is None and
            style.pbrMetallicRoughness.metallicFactor==0, "AutoFace material mismatch")
    body_tex = body.pbrMetallicRoughness.baseColorTexture
    orig_mat = original.materials[old.material]
    orig_tex = orig_mat.pbrMetallicRoughness.baseColorTexture
    base_id = 4 if len(images)>4 else original.textures[orig_tex.index].source
    require(g.textures[body_tex.index].source==base_id and (body_tex.texCoord or 0)==0 and
            body.normalTexture==orig_mat.normalTexture and
            body.pbrMetallicRoughness.metallicRoughnessTexture==orig_mat.pbrMetallicRoughness.metallicRoughnessTexture,
            "Body material mismatch")
    report["readback"] = dict(topology_and_winding=True,shared_original_vertex_indices=True,
        positions_uv0_byte_identical=True,referenced_normals_byte_identical=True,original_jpegs_byte_identical=True,
        uv1_byte_identical=True,face_material_uv1_only=True,body_material_uv0=True)


def attach(source, run, texture, out, base=None, dense_uv1=False):
    source,run,texture,out = map(Path,(source,run,texture,out))
    out.mkdir(parents=True,exist_ok=True)
    for name in ("Aoi.glb","attach.json"):
        require(not (out/name).exists(),f"{out/name} exists, choose a new output folder")
    source_hash = file_hash(source)
    frame_path = run/"frame.json"
    tri_path = run/"original_triangles.npz"
    result_path = run/"result.json"
    manifest = read_json(result_path) if result_path.is_file() else {}
    if manifest.get("input_sha256"):
        require(source_hash == manifest["input_sha256"], "Partition source GLB hash mismatch")
    frame = read_json(frame_path)
    center,span,n = np.array(frame["center"],float),float(frame["span"]),int(frame["size"])
    require(center.shape==(2,) and np.isfinite(center).all() and np.isfinite(span) and span>0 and n>0, "Invalid partition frame")
    original = gl.GLTF2.load_binary(str(source))
    require(len(original.buffers)==len(original.nodes)==len(original.meshes)==len(original.meshes[0].primitives)==1,
            "Expected the source Tripo single-mesh GLB, not an already processed model")
    node = original.nodes[0]
    require(node.mesh==0 and not (node.matrix or node.translation or node.rotation or node.scale or node.skin is not None),
            "Expected baked node transform")
    require(len(original.images)==3 and all(im.mimeType=="image/jpeg" for im in original.images),
            "Expected three embedded source JPEGs")
    blob = original.binary_blob()
    report = dict(schema="AutoFace/1",input_sha256=source_hash,frame=frame,frame_sha256=file_hash(frame_path),
        triangles_sha256=file_hash(tri_path),validated_run_hash=bool(manifest.get("input_sha256")),
        jpeg_sha256=[digest(image_bytes(original,blob,i)) for i in range(3)],new_maps=[],
        versions=dict(numpy=np.__version__,opencv=cv2.__version__,pygltflib=gl.__version__))
    g = copy.deepcopy(original)
    raw = bytearray(blob)
    body = g.meshes[0].primitives[0]
    require(body.mode in (None,4) and body.attributes.TEXCOORD_1 is None and not body.targets,
            "Expected a single indexed UV0 triangle mesh")
    pos = array(original,blob,body.attributes.POSITION,"VEC3",5126)
    index = g.accessors[body.indices]
    require(index.componentType in (5123,5125), "Expected 16 or 32 bit source indices")
    tri = array(original,blob,body.indices,"SCALAR",index.componentType).reshape(-1,3)
    require(tri.max()<len(pos),"Source index out of bounds")
    with np.load(tri_path,allow_pickle=False) as archive:
        ids = archive["face_indices"]
    require(ids.ndim==1 and ids.dtype.kind in "iu" and 0<len(ids)<len(tri) and
            ids.min()>=0 and ids.max()<len(tri) and (ids[1:]>ids[:-1]).all(), "Invalid partition triangle IDs")
    require(manifest.get("metrics",{}).get("face_triangles",len(ids))==len(ids),"Partition triangle count mismatch")
    patch = np.zeros(len(tri),bool)
    patch[ids] = True
    if __package__:
        from .extend import extend
    else:
        from extend import extend
    patch=extend(run,patch,tri,pos,center,n,span)
    if __package__:from .hairfix import filter_hair
    else:from hairfix import filter_hair
    before=np.flatnonzero(patch)
    surface={}
    kept,report['hair']=filter_hair(source,run,before,surface)
    if surface and len(before)>len(kept):
        if __package__:from .fringe import continue_strand
        else:
            import sys
            sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
            from export.fringe import continue_strand
        expanded=continue_strand(run,surface,pos,tri,np.setdiff1d(before,kept))
        recovered=np.intersect1d(expanded,kept)
        kept=np.setdiff1d(kept,recovered)
        report['hair'].update(tip_extension=int(len(recovered)),total_excluded=int(len(before)-len(kept)),uv0_support=len(expanded))
    else:expanded=np.array([],dtype=int)
    patch[:]=False;patch[kept]=True
    # Recover tiny enclosed UV0 islands. Only fill when every boundary
    # edge meets AutoFace. Actual fringe sheets and open seams stay UV0.
    from scipy.sparse import coo_matrix,csgraph
    fv=np.unique(tri[kept])
    margin=.06*span
    region=((pos>=pos[fv].min(0)-margin)&(pos<=pos[fv].max(0)+margin)).all(1)
    candidates=np.flatnonzero(region[tri].all(1)&~patch)
    combined=np.r_[candidates,kept]
    _,vertex_remap=np.unique(np.ascontiguousarray(pos[tri[combined].ravel()]).view(np.dtype((np.void,12))).ravel(),return_inverse=True)
    q=vertex_remap.reshape(-1,3)
    pairs=np.sort(np.stack((q.ravel(),np.roll(q,1,1).ravel()),1),axis=1).astype('i8')
    edge=((pairs[:,0]<<32)+pairs[:,1]).reshape(-1,3)
    inside=edge[:len(candidates)]
    order=np.argsort(inside.ravel())
    seq=inside.ravel()[order]
    links=np.flatnonzero(seq[1:]==seq[:-1])
    graph=coo_matrix((np.ones(len(links),'u1'),(order[links]//3,order[links+1]//3)),shape=(len(candidates),)*2)
    _,groups=csgraph.connected_components(graph,directed=False)
    counts=np.bincount(groups)
    face_edges,times=np.unique(edge[len(candidates):],return_counts=True)
    boundary=face_edges[times==1]
    recovered=[]
    for tag in np.flatnonzero(counts<=8):
        sel=np.flatnonzero(groups==tag)
        eid,times=np.unique(inside[sel],return_counts=True)
        border=eid[times==1]
        if len(border)>=3 and np.isin(border,boundary).all() and times.max()<=2:
            recovered.extend(candidates[sel].tolist())
    if recovered:
        patch[recovered]=True
        kept=np.flatnonzero(patch)
        expanded=np.setdiff1d(expanded,recovered)
    report['hair'].update(enclosed_triangles=recovered,total_excluded=int(len(np.setdiff1d(before,kept))))
    np.savez_compressed(out/'excluded.npz',body_indices=np.setdiff1d(before,kept).astype('u4'))
    if base is None:
        if __package__:from .seam import bake
        else:
            import sys
            sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
            from export.seam import bake
        report["uv0_repair"]=bake(source,run,out,extra=np.union1d(expanded,np.setdiff1d(before,kept)))
        base=out/"Base.png"
    report["original_patch_triangles"]=len(ids)
    report["coverage_extra"]=int(patch.sum()-len(ids))
    np.savez_compressed(out/'face_indices.npz',face_indices=np.flatnonzero(patch).astype('u4'))
    face_tri = tri[patch]
    live = np.unique(face_tri)
    # Match the partition projection. xy() uses integer pixel centers and glTF V points down.
    pixel = (pos[live,:2]-center)*[n/span,-n/span]+(n-1)/2
    if __package__:
        from .extend import unwrap
    else:
        from extend import unwrap
    seen=np.isin(live,np.unique(tri[ids]))
    corrected=unwrap(run,pos[live],pixel,n,span,seen)
    error=np.linalg.norm(pixel-corrected,axis=1)
    report.update(uv1_inner_wall_vertices=int((error>.01).sum()),uv1_correction_max_px=float(error.max()))
    uv = ((corrected+.5)/n).astype("<f4")
    np.savez_compressed(out/'uv1.npz',live=live,uv=uv)
    require(np.isfinite(uv).all() and uv.min()>=0 and uv.max()<=1,"Face UVs outside the partition frame")
    report.update(vertices=len(pos),triangles=len(tri),face_triangles=len(face_tri),body_triangles=int((~patch).sum()),
        face_vertices=len(live),uv1_mode="dense" if dense_uv1 else "sparse",uv1_min=uv.min(0).tolist(),
        uv1_max=uv.max(0).tolist(),face_material="AutoFace",runtime_tangents_on_original_body=body.attributes.TANGENT is None)
    normals = array(g,raw,body.attributes.NORMAL,"VEC3",5126)
    norm = np.linalg.norm(normals,axis=1)
    require(len(norm)==len(pos) and np.isfinite(norm).all(), "Invalid source normals")
    bad = np.flatnonzero(norm==0)
    used = np.zeros(len(pos),bool)
    used[tri] = True
    require(not used[bad].any() and not normals[bad].any(),"Cannot silently change referenced or nonzero normals")
    require(np.max(np.abs(norm[norm>0]-1)) < 5e-4,"Unexpected non-unit normal")
    normals[bad] = (0.,1.,0.)
    del normals
    report["unused_zero_normals_fixed"] = bad.tolist()

    # Partition the same index buffer in place. Both primitives retain the
    # source POSITION/NORMAL/TEXCOORD_0 accessors and original vertex IDs.
    face = copy.deepcopy(body)
    g.meshes[0].primitives.append(face)
    face.indices = len(g.accessors)
    g.accessors.append(copy.deepcopy(index))
    bv = g.bufferViews[index.bufferView]
    require(not index.byteOffset and tri.nbytes==bv.byteLength, "Expected dedicated index buffer")
    offset=0
    for acc,buf in [(index,tri[~patch]),(g.accessors[face.indices],face_tri)]:
        start=(bv.byteOffset or 0)+offset
        raw[start:start+buf.nbytes] = buf.tobytes()
        acc.byteOffset=offset
        acc.count=int(buf.size)
        acc.min=[int(buf.min())]
        acc.max=[int(buf.max())]
        offset += buf.nbytes
    face.attributes.TEXCOORD_1,report["uv1_storage_bytes"] = add_uv1(g,raw,len(pos),live,uv,dense_uv1)
    payload,meta = load_png(texture)
    report["new_maps"].append(meta)
    g.samplers.append(gl.Sampler(magFilter=9729,minFilter=9987,wrapS=33071,wrapT=33071))
    tex = add_texture(g,raw,"AutoFace",payload,len(g.samplers)-1)
    face.material = len(g.materials)
    g.materials.append(gl.Material(name="AutoFace",doubleSided=False,pbrMetallicRoughness=
        gl.PbrMetallicRoughness(baseColorTexture=gl.TextureInfo(index=tex,texCoord=1),
                                metallicFactor=0.,roughnessFactor=1.)))
    if base is not None:
        # Preserve the original JPEG and material as a non-required UV0
        # variant. Viewers that ignore variants still display the new base.
        original_body = body.material
        alt = copy.deepcopy(g.materials[original_body])
        old = g.textures[alt.pbrMetallicRoughness.baseColorTexture.index]
        src_im = cv2.imdecode(np.frombuffer(image_bytes(original,blob,old.source),"u1"),cv2.IMREAD_COLOR)
        payload,meta = load_png(Path(base),src_im.shape[:2])
        report["new_maps"].append(meta)
        texture_id = add_texture(g,raw,"AutoBody",payload,old.sampler)
        alt.name="AutoBody"
        alt.pbrMetallicRoughness.baseColorTexture=gl.TextureInfo(index=texture_id,texCoord=0)
        body.material=len(g.materials)
        g.materials.append(alt)
        ext="KHR_materials_variants"
        require(ext not in g.extensions,"Source already contains variants")
        g.extensionsUsed.append(ext)
        g.extensions[ext]={"variants":[{"name":"Original UV0"}]}
        body.extensions[ext]={"mappings":[{"material":original_body,"variants":[0]}]}
    g.buffers[0].byteLength=len(raw)
    g.set_binary_blob(raw)
    with tempfile.TemporaryDirectory(prefix=".attach-",dir=out) as tmp:
        target=Path(tmp)/"Aoi.glb"
        g.save_binary(str(target))
        verify(target,original,tri,patch,live,uv,bad,report)
        report.update(output_sha256=file_hash(target),output_bytes=target.stat().st_size,
                      growth_bytes=target.stat().st_size-source.stat().st_size)
        meta=Path(tmp)/"attach.json"
        meta.write_text(json.dumps(report,indent=2,ensure_ascii=False,allow_nan=False)+"\n",encoding="utf8")
        target.rename(out/target.name)
        meta.rename(out/meta.name)
    return report


if __name__=="__main__":
    ap=argparse.ArgumentParser(description=__doc__)
    for k in ("input","partition","texture","out"):
        ap.add_argument("--"+k,required=True,type=Path)
    ap.add_argument("--base",type=Path,help="Opaque replacement for the source base-color atlas, same dimensions")
    ap.add_argument("--dense-uv1",action="store_true",help="Write full UV1 for readers without core sparse accessors")
    args=ap.parse_args()
    stats=attach(args.input,args.partition,args.texture,args.out,args.base,args.dense_uv1)
    print(json.dumps({k:stats[k] for k in ("face_triangles","face_vertices","uv1_mode","uv1_storage_bytes","output_bytes","output_sha256")}))
