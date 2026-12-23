"""Keep foreground hair on the source material without cutting any triangles.

Only the Tripo GLB, region masks and current face triangle indices are read.
No GPU, subject-specific landmark constants or precomputed template is used.
"""
import json
from pathlib import Path

import cv2
import numpy as np
from pygltflib import GLTF2
from scipy.optimize import least_squares
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components


def _read_source(source, patch):
    asset = GLTF2.load_binary(str(source))
    if len(asset.meshes)!=1 or len(asset.meshes[0].primitives)!=1:
        raise ValueError("Expected original single-primitive Tripo GLB.")
    raw = asset.binary_blob()
    prim = asset.meshes[0].primitives[0]
    def data(i):
        buf = asset.bufferViews[i]
        a = buf.byteOffset or 0
        return memoryview(raw)[a:a+buf.byteLength]
    def array(i,width):
        acc = asset.accessors[i]
        if asset.bufferViews[acc.bufferView].byteStride or acc.sparse:
            raise ValueError("Expected packed Tripo buffers.")
        dt = {5126:"<f4",5125:"<u4",5123:"<u2"}[acc.componentType]
        return np.frombuffer(data(acc.bufferView),dt,acc.count*width,
                             offset=acc.byteOffset or 0).reshape(-1,width)
    if patch.min()<0 or patch.max()>=asset.accessors[prim.indices].count//3:
        raise ValueError("Out of bounds patch indices.")
    tri = array(prim.indices,1).reshape(-1,3)[patch]
    pos = array(prim.attributes.POSITION,3)[tri]
    uv = array(prim.attributes.TEXCOORD_0,2)[tri].mean(1)
    tex = asset.materials[prim.material].pbrMetallicRoughness.baseColorTexture
    img = asset.images[asset.textures[tex.index].source]
    atlas = cv2.imdecode(np.frombuffer(data(img.bufferView),"u1"),cv2.IMREAD_COLOR)
    # OpenCV remap has a 32767-pixel limit per dimension.
    samples = []
    for chunk in np.array_split(uv,max(1,(len(uv)+15999)//16000)):
        q = (chunk*atlas.shape[1::-1]-.5).astype("f4")[:,None,:]
        samples.append(cv2.remap(atlas,q,None,cv2.INTER_LINEAR,borderMode=cv2.BORDER_WRAP)[:,0,:])
    return pos, np.concatenate(samples)


def filter_hair(source, regions_dir, patch, surface=None):
    """Return kept source triangle IDs and a JSON-safe diagnostic map.

    Input and output indices use the original GLB primitive order. A removed
    ID must remain in the body primitive with UV0, not be deleted from the mesh.
    """
    source,regions_dir = Path(source),Path(regions_dir)
    patch = np.asarray(patch)
    if patch.ndim!=1 or patch.dtype.kind not in "ui" or not len(patch):
        raise ValueError("Expected a 1-D, nonempty vector of integer triangle IDs.")
    def read(name):
        return json.loads((regions_dir/name).read_text(encoding="utf8"))
    f,d = read("frame.json"),read("features.json")
    lab = cv2.imread(str(regions_dir/"labels.png"),cv2.IMREAD_GRAYSCALE)
    raw_front = regions_dir/"face.png" if (regions_dir/"face.png").is_file() else regions_dir/"raw_0.png"
    front = cv2.imread(str(raw_front),cv2.IMREAD_COLOR)
    n = int(f["size"])
    if front is None or lab is None or lab.shape!=(n,n) or front.shape[:2]!=lab.shape:
        raise ValueError("Expected original front image and label map in its face frame.")
    D = float(d["eye_distance"])
    landmarks = np.array(d["pixels"],float)
    eye_center = landmarks[11:23].mean(0)
    pos,color = _read_source(source,patch)
    scale = n/f["span"]
    poly = (pos[:,:,:2]-np.asarray(f["center"]))*[scale,-scale]+(n-1)/2
    centers = poly.mean(1)
    x,y = np.clip(np.rint(centers).astype(int),0,n-1).T
    u,v = (np.column_stack([x,y])-eye_center).T/D
    z = (pos[:,:,2]*scale).mean(1).astype(float)
    classes = lab[y,x]
    # Keep the entire projected triangle clear of the detected eyes and lash ink,
    # including the back side of folded eyelid geometry.
    eye = np.isin(lab,[2,3,7,8])
    if not eye.any():
        raise ValueError("Partition eye masks missing.")
    dist = cv2.distanceTransform(np.uint8(~eye),cv2.DIST_L2,5)[y,x]/D
    radius = np.linalg.norm(poly-centers[:,None,:],axis=2).max(1)/D
    # Also guard the original lateral lash tips that extend beyond the initial
    # segmentation. Estimate the upper lid height for each eye separately.
    upper_lid = np.where(u<0,landmarks[12,1],landmarks[18,1])
    allowed = (dist>radius+.002)&(y<upper_lid)
    report = dict(input_triangles=len(patch),removed_triangles=0,kept_triangles=len(patch),
                  frame_image=raw_front.name,method="upper face depth, UV0 pigment and longitudinal support")
    if (classes==1).sum()<50:
        report["review"] = "insufficient_skin_seed"
        return patch.copy(),report
    # Fit the upper facial envelope to bright skin triangles. The robust
    # loss suppresses the eyebrow ridge and hair highlights. No pose edits.
    b,g,r = color.astype(float).T
    tone = np.median(color[classes==1],axis=0)
    skin = (g>.82*tone[1])&(r>.86*tone[2])&(classes==1)&(v<0)&(dist>.04)
    terms = np.column_stack([np.ones_like(u),u,v,u*u,v*v,u*v,u*u*v,u**4])
    if skin.sum()<50 or np.linalg.matrix_rank(terms[skin])<terms.shape[1]:
        report["review"] = "insufficient_upper_face_support"
        return patch.copy(),report
    a,c = poly[:,1]-poly[:,0],poly[:,2]-poly[:,0]
    area = .5*(a[:,1]*c[:,0]-a[:,0]*c[:,1])
    norm = max(1e-6,np.median(np.abs(area[skin])))
    weight = np.sqrt(.2+.8*np.clip(area[skin]/norm,0,1))
    fit = terms[skin]
    initial = np.linalg.lstsq(fit,z[skin],rcond=None)[0]
    result = least_squares(lambda coeff: weight*(fit@coeff-z[skin]),initial,
                           loss="soft_l1",f_scale=.006*D)
    if surface is not None:
        surface.update(coefficients=result.x.tolist(),scale=scale,D=D,center=eye_center.tolist(),origin=f['center'],n=n)
    relief = (z-terms@result.x)/D
    # A horizontal brow is too short in the vertical direction. Long hair
    # may cross a highlight, so allow a gap only when its depth is decisive.
    ref = np.percentile(color[skin],55,axis=0)
    def dark(bgr):
        return (bgr[...,2]<.92*ref[2])&(bgr[...,1]<.78*ref[1])
    field = cv2.dilate(dark(front).astype("u1"),np.ones((3,max(3,round(.024*D))),"u1"))
    h = max(3,round(.17*D))
    streak = cv2.blur(field.astype("f4"),(3,h),anchor=(1,h-1))[y,x]
    noise = np.median(np.abs(relief[skin]))
    threshold = max(.03,4.4*noise)
    strand = (relief>threshold)&(streak>.66)&dark(color)
    highlight = (relief>max(.057,1.36*threshold))&(streak>.36)
    proposal = allowed&(strand|highlight)
    remove = np.zeros(len(patch),bool)
    if proposal.any():
        # Reconnect texture splits in a disposable graph. Isolated slivers
        # near eye creases would expose fragments of the old artwork.
        verts,inv = np.unique(pos[proposal].reshape(-1,3),axis=0,return_inverse=True)
        loc = inv.reshape(-1,3)
        graph = coo_matrix((np.ones(loc.size,'u1'),(loc.ravel(),np.roll(loc,1,axis=1).ravel())),
                           shape=(len(verts),len(verts)))
        _,components = connected_components(graph,directed=False)
        ids = components[loc[:,0]]
        support = np.bincount(ids)
        remove[proposal] = support[ids]>=5
        report["retained_hair_groups"] = int((support>=5).sum())
    kept = patch[~remove]
    report.update(kept_triangles=len(kept),removed_triangles=int(remove.sum()),
                  fit_samples=int(skin.sum()),fit_median_error_eye_units=float(noise),
                  depth_threshold_eye_units=float(threshold),
                  rejected_isolated_fragments=int((proposal&~remove).sum()),
                  dark_strand_triangles=int((remove&strand).sum()),
                  highlight_extension_triangles=int((remove&~strand).sum()),
                  guarded_candidate_triangles=int(((strand|highlight)&~allowed).sum()),
                  removed_centroid_labels={str(k):int((classes[remove]==k).sum()) for k in np.unique(classes)})
    return kept,report
