"""Compare FaceLab morph panels without relying on vertex offsets or an absolute face size."""
import argparse,json,numpy as np
from pathlib import Path
from rig.build import Model
from PIL import Image
import io
def data(f):
    meta=json.loads(f.with_name('shapes.json').read_bytes())
    m=Model(f);assert m.hash==meta['glb_sha256']
    parts={k['part']:slice(k['offset'],k['offset']+k['vertices']) for k in meta['panels']}
    albedo=m.g['materials'][1]['pbrMetallicRoughness']['baseColorTexture']['index']
    img=m.g['images'][m.g['textures'][albedo]['source']]
    im=np.array(Image.open(io.BytesIO(m.view(img['bufferView']))))
    return m,meta,parts,im
def compare(a,b):
    old,src,u,bg=data(a);new,dst,v,fg=data(b)
    pa=old.vertices(1,'POSITION');pb=new.vertices(1,'POSITION')
    report={'baseline':old.hash,'candidate':new.hash,'same_keys':list(src['keys'])==list(dst['keys']),'sides':{}}
    assert report['same_keys']
    assert bg.shape==fg.shape and bg.shape[:2]==(4096,4096)
    report['same_iris_texture']=bool(np.array_equal(bg[2048:,:2048],fg[2048:,:2048]))
    report['same_skin_texture']=bool(np.array_equal(bg[:2048,:2048],fg[:2048,:2048]))
    for side in 'RL':
        eye=side+'_Eye'
        aeye,beye=pa[u[eye]],pb[v[eye]]
        r=report['sides'][side]=dict(
            same_eye_uv=bool(np.array_equal(old.vertices(1,'TEXCOORD_1')[u[eye]],new.vertices(1,'TEXCOORD_1')[v[eye]])),
            max_eye_change_mm=float(np.max(np.linalg.norm(aeye-beye,axis=1))*1000))
        for part in ['Upper','Lower']:
            tag=side+'_'+part
            p=pa[u[tag]].reshape(16,-1,3)
            q=pb[v[tag]].reshape(16,-1,3)
            rim=np.linalg.norm(p[-1 if part=='Upper' else 0]-q[-1 if part=='Upper' else 0],axis=1)*1000
            r[part]=dict(rim_median_mm=float(np.median(rim)),rim_max_mm=float(rim.max()),samples=len(rim),unchanged=int((rim<1e-4).sum()))
        tag=side+'_Brow'
        r['brow_width_mm']=[float(np.ptp(p[t[tag],0])*1000) for p,t in [(pa,u),(pb,v)]]
        assert r['max_eye_change_mm']<.005 and r['same_eye_uv']
    assert report['same_skin_texture'] and report['same_iris_texture']
    return report
if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for field in ['baseline','candidate','out']:p.add_argument('--'+field,type=Path,required=True)
    a=p.parse_args()
    x=compare(a.baseline,a.candidate)
    a.out.write_text(json.dumps(x,indent=2),encoding='utf8')
    print(a.out,x['sides']['R'])