"""组装同一角色的骨架、权重和双材质网格。"""
import argparse,json,sys,subprocess
from pathlib import Path
import numpy as np
sys.dont_write_bytecode=True
sys.path.insert(0,str(Path(__file__).resolve().parent))
from fit import NAMES, LIB, check, Model, key, summarize
from build import Writer

class Rig:
    def __init__(self,folder,data):
        self.g=json.loads((folder/'skeleton.json').read_text(encoding='utf8'))
        self.ibm=data['ibm']
    def attr(self,i):
        check(i==0,'Unknown inverse bind matrices')
        return self.ibm

def main(src,skin,out,target):
    dest=out/'Aoi.glb'
    check(dest.resolve()!=src.resolve(),'Input equals output')
    out.mkdir(parents=True,exist_ok=True)
    m=Model(src)
    bins=out/'body.bin'
    subprocess.run(['node',str(LIB/'simplify.mjs'),str(src),str(bins),str(target),'14'],check=True)
    tris=[np.fromfile(bins,'<u4').reshape(-1,3),m.triangles(1)]
    data=np.load(skin/'skin.npz',allow_pickle=False)
    fit=json.loads((skin/'fit.json').read_text(encoding='utf8'))
    rig=Rig(skin,data)
    writer=Writer(m,rig)
    writer.g['asset']['generator']='FaceLab automatic A-pose fit / meshoptimizer'
    writer.g['meshes'][0]['name']='Character'
    keys=data['keys']
    j,w=data['j'].copy(),data['w'].copy()
    allpos=m.vertices(0,'POSITION')
    check(np.array_equal(m.vertices(1,'POSITION'),allpos),'Expected common position buffer')
    check(np.array_equal(np.unique(key(allpos[np.unique(np.concatenate([m.triangles(i).ravel() for i in range(2)]))])),keys),'Geometry/skin pairing failed')
    # The same spatial key occurs on both sides of the face boundary.
    face_pos=allpos[np.unique(tris[1])]
    rigid=np.searchsorted(keys,key(face_pos))
    head=NAMES.index('Head')
    forced=int(((j[rigid,0]!=head)|(w[rigid,0]!=1)).sum())
    j[rigid]=[head,0,0,0]
    w[rigid]=[1,0,0,0]
    report=dict(source=fit['source_sha256'],texture=m.hash,method='geometry-derived skin, exact same-position lookup',
                rigid_face_records=len(rigid),forced_head=forced,head=NAMES.index('Head'),
                budget=json.loads(Path(str(bins)+'.json').read_text()),surfaces=[])
    for i,t in enumerate(tris):
        keep,inv=np.unique(t,return_inverse=True)
        attrs={a:m.vertices(i,a)[keep] for a in m.prims[i]['attributes']}
        ids=np.searchsorted(keys,key(attrs['POSITION']))
        check(np.array_equal(keys[ids],key(attrs['POSITION'])),'Inexact vertex match')
        attrs['JOINTS_0']=j[ids]
        attrs['WEIGHTS_0']=w[ids]
        if i==1:check((j[ids,0]==head).all() and (w[ids,0]==1.).all(),'Rigid face')
        writer.surface(i,inv.reshape(-1,3),attrs)
        report['surfaces'].append(dict(material=writer.g['materials'][i]['name'],vertices=len(keep),triangles=len(t),
            influence_counts=summarize(j[ids],w[ids]),max_sum_error=float(abs(w[ids].sum(1)-1).max())))
    temp=dest.with_suffix('.part')
    writer.save(temp)
    read=Model(temp)
    for i,t in enumerate(tris):
        for a in m.prims[i]['attributes']:
            check(np.array_equal(read.vertices(i,a)[read.triangles(i)],m.vertices(i,a)[t]),'Lost '+a)
    report.update(verified_attributes=True,sha256=read.hash,bytes=temp.stat().st_size)
    temp.replace(dest)
    (out/'mesh.json').write_text(json.dumps(report,indent=2,allow_nan=False),encoding='utf8')
    print('Ready',dest,read.hash,forced,'extra locked',flush=True)
if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--src',type=Path,required=True)
    p.add_argument('--skin',type=Path,required=True)
    p.add_argument('--out',type=Path,required=True)
    p.add_argument('--target',type=int,default=208000)
    a=p.parse_args()
    main(a.src,a.skin,a.out,a.target)
