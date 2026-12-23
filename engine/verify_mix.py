"""FaceLab geometry regression. Checks the generated model, independent of the UE player."""
import json,argparse,hashlib
from pathlib import Path
from rig.build import Model
import numpy as np
def verify(folder):
    path=folder/'Aoi.glb';m=Model(path)
    meta=json.loads((folder/'shapes.json').read_bytes())
    assert hashlib.sha256(path.read_bytes()).hexdigest()==meta['glb_sha256']
    panels={k['part']:slice(k['offset'],k['offset']+k['vertices']) for k in meta['panels']}
    names=m.g['meshes'][0]['extras']['targetNames']
    def delta(i,key):
        return m.attr(m.prims[i]['targets'][names.index(key)]['POSITION'])
    for mood in ['Joy','Angry','Sad','Surprise']:
        for i in range(2):
            assert np.array_equal(delta(i,mood),sum(delta(i,mood+k) for k in ['Brow','Lid_R','Lid_L','Mouth']))
    base=m.vertices(1,'POSITION').astype('f8')*1e3
    def part(key,p):
        return delta(1,key)[panels[p]].astype('f8')*1e3
    report={'glb_sha256':meta['glb_sha256'],'keys':len(names),'mood_reconstruction_exact':True,'eyes':{},'notes':'Physical rim aperture in frontal projection. Clamp intentional overlap to zero. 101 weights per eye per mood. Mouth layers must stay independent of blink.'}
    for side in ('R','L'):
        idx=panels[side+'_Eye']
        for mode in ['Neutral','Joy','Angry','Sad','Surprise']:
            lids=[]
            for pos in ('Upper','Lower'):
                tag=side+'_'+pos
                p=base[panels[tag]]
                c=part('Blink_'+side,tag);mid=part('BlinkMid_'+side,tag)
                shape=part(mode+'Lid_'+side,tag) if mode!='Neutral' else p*0
                w=np.linspace(0.,1.,101)[:,None,None]
                pts=(p+c*w+mid*4*w*(1.-w)+shape*(1.-w)).reshape(len(w),16,-1,3)
                assert np.isfinite(pts).all()
                lids.append(pts[:,-1 if pos=='Upper' else 0,:,1])
            gap=np.maximum(0,lids[0]-lids[1])
            curve=gap.sum(axis=1)/gap[0].sum()
            rec=dict(max_reopening=float(np.maximum(0,np.diff(curve)).max()),final_max_gap_mm=float(gap[-1].max()),opening_fraction=curve[::10].round(5).tolist(),max_step=float(abs(np.diff(curve)).max()))
            report['eyes'][side+'_'+mode]=rec
            assert rec['final_max_gap_mm']<1.e-4 and rec['max_reopening']<1.e-6
        for name in ['Blink_'+side,'BlinkMid_'+side]:
            for region in ['LipRim','Teeth','Tongue','OralCavity','R_Brow','L_Brow']:
                assert not np.any(part(name,region))
    report['blink_mouth_brow_isolation']=True
    return report
if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--folder',type=Path,required=True);p.add_argument('--out',type=Path,required=True)
    a=p.parse_args()
    res=verify(a.folder);a.out.write_text(json.dumps(res,indent=2),encoding='utf8')
    print(res['eyes']['R_Joy'])