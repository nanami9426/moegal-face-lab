"""Functional checks for the supplied pair. Temporary assets live under --out."""
from pathlib import Path
import argparse,json,tempfile
import numpy as np
from fix import patch, Model, sha, angle, require

def check(source,eyes,folder):
    folder.mkdir(parents=True,exist_ok=True)
    before=Model(source)
    old=before.vertices(1,'NORMAL').astype(float)
    results={}
    with tempfile.TemporaryDirectory(dir=folder) as t:
        out=Path(t)/'Aoi.glb'
        full=patch(source,eyes,out,1.)
        target=Model(out).vertices(1,'NORMAL').astype(float)
        same=patch(source,eyes,out,1.)
        require(same==full,'Nondeterministic GLB')
        results['deterministic_full_sha256']=full['result_sha256']
        patch(source,eyes,out,.5)
        half=Model(out).vertices(1,'NORMAL').astype(float)
        error=np.abs(angle(old,target)-angle(old,half)-angle(half,target))
        results['half_strength_max_arc_error_deg']=float(error.max())
        require(error.max()<1e-4,'Half strength did not stay on the expected angular arc')
        require(np.all(angle(old,half)<=angle(old,target)+1e-5),'Half strength exceeded full shift')
        m=json.loads(eyes.read_bytes())
        m['crops']['R_white']=m['crops']['L_white']
        invalid=Path(t)/'invalid.json'
        invalid.write_text(json.dumps(m),encoding='utf8')
        cases=[('zero',source,eyes,0.),('over',source,eyes,1.1),('nan',source,eyes,float('nan')),
               ('overlap',source,invalid,1.),('in_place',out,eyes,1.)]
        rejected=[]
        prior=sha(out.read_bytes())
        for name,src,meta,v in cases:
            try:patch(src,meta,out,v)
            except ValueError:rejected.append(name)
            else:raise AssertionError('invalid case accepted '+name)
            require(sha(out.read_bytes())==prior,'Invalid operation overwrote previous output')
        results['rejected_without_overwrite']=rejected
    require(sha(source.read_bytes())==before.hash,'Changed source')
    results['source_sha256']=before.hash
    (folder/'tests.json').write_text(json.dumps(results,indent=2),encoding='utf8')
    print('PASS',results)

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--input',type=Path,required=True)
    p.add_argument('--eyes',type=Path,required=True)
    p.add_argument('--out',type=Path,required=True)
    a=p.parse_args()
    check(a.input,a.eyes,a.out)
