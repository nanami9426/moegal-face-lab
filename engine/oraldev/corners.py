"""Read-only GLB mouth-corner inspection over shape-key weight trajectories."""
from pathlib import Path
import sys,json,argparse,time
import numpy as np
HERE=Path(__file__).resolve().parent
sys.dont_write_bytecode=True
sys.path.insert(0,str(HERE.parent/'qa'))
from inspect_shapes import Model,geometry,dot,mag,require

def strict(a,b):
    # Moller-Trumbore on triangle edges, rejecting endpoint and coplanar contact.
    o,p,q=b.transpose(1,0,2)
    e=p-o; f=q-o
    ok=np.zeros(len(a),bool)
    eps=1e-7
    for i in range(3):
        v=a[:,i]
        d=a[:,(i+1)%3]-v
        h=np.cross(d,f)
        det=dot(e,h)
        good=np.abs(det)>1.e-10*np.maximum(mag(d)*mag(e)*mag(f),1.e-25)
        det[~good]=1.
        s=v-o;t=np.cross(s,e)
        u=dot(s,h)/det
        v=dot(d,t)/det
        r=dot(f,t)/det
        ok|=good&(u>eps)&(v>eps)&(u+v<1-eps)&(r>eps)&(r<1.-eps)
    return ok

def ranges(x):
    a,b,c=x.transpose(1,0,2)
    return np.minimum(a,np.minimum(b,c)),np.maximum(a,np.maximum(b,c))

def candidates(p,d,t,ids):
    # Endpoint extrema bound every linearly interpolated triangle throughout a key.
    # Keep only pairs with possible overlap at a common weight on all axes.
    a,b=ranges(p[t]);c,e=ranges((p+d)[t])
    lo=np.minimum(a,c).T.copy();hi=np.maximum(b,e).T.copy()
    ok=np.ones((len(ids),len(t)),bool)
    for j in (2,1,0):
        ok &= hi[j,ids,None]>=lo[j]
        ok &= hi[j,None,:]>=lo[j,ids,None]
    i,k=np.nonzero(ok)
    i=ids[i]
    keep=(i!=k)&(~np.isin(k,ids)|(i<k))
    i=i[keep];k=k[keep]
    # Exclude exact coincident shared edges, including duplicated UV vertices.
    _,merge=np.unique(p,axis=0,return_inverse=True)
    verts=merge.ravel()[t]
    common=(verts[i,:,None]==verts[k,None,:]).any(2).sum(1)
    i=i[common<2];k=k[common<2]
    x=np.column_stack([b[i]-a[k],b[k]-a[i]])
    y=np.column_stack([e[i]-c[k],e[k]-c[i]])
    sign=y-x
    cross=-x/np.where(sign!=0,sign,1.)
    start=np.where(sign>0,cross,0).max(1)
    end=np.where(sign<0,cross,1).min(1)
    good=(start<=end+1e-8)&(start<=1+1e-8)&(end>=-1e-8)
    return i[good],k[good],start[good]-1e-8,end[good]+1e-8

def flagged(p,d,t):
    # Same simultaneous direction test as inspect_shapes.geometry_change.
    e,f,n=geometry(p,t);u,v,q=geometry(d,t)
    l=np.cross(e,v)+np.cross(u,f)
    def interval(b,c):
        a=1+1e-7
        disc=np.maximum(b*b-4*a*c,0.)
        root=np.sqrt(disc)
        with np.errstate(divide='ignore',invalid='ignore'):
            end=1+b+c
            tm=np.clip(np.divide(-.5*b,c,out=np.zeros(len(c)),where=c>0),0,1)
            minimum=np.minimum(end,1+tm*(b+c*tm))
            lo=np.where(b<0,2*a/(-b+root),(-b-root)/(2*c))
            hi=np.where(c>0,(-b+root)/(2*c),1.)
            return np.where(minimum< -1e-7,lo,2.),np.minimum(hi,1.)
    sq=dot(n,n)
    mask=n[:,2]>.1*np.sqrt(sq)
    z=np.where(mask,n[:,2],1.)
    lo,hi=interval(dot(n,l)/sq,dot(n,q)/sq)
    x,y=interval(l[:,2]/z,q[:,2]/z)
    ids=np.where(mask&(np.maximum(lo,x)<np.minimum(hi,y)))[0]
    # Endpoints plus all real stationary weights of squared triangle area.
    records=[]
    for i in ids:
        m=n[i];v=l[i];b=q[i]
        roots=np.roots([4*b@b,6*b@v,2*v@v+4*b@m,2*m@v])
        r=np.r_[0.,1.,roots.real[(abs(roots.imag)<1e-7)&(roots.real>0)&(roots.real<1)]]
        area=.5*mag(m+r[:,None]*(v+r[:,None]*b))
        records.append(dict(id=int(i),area_mm2=float(area.min()),fraction=float(area.min()/area[0]),weight=float(r[area.argmin()])))
    return ids,records

def check(path,steps):
    src=path/'Aoi.glb' if path.is_dir() else path
    meta=json.loads(src.with_name('shapes.json').read_bytes())
    m=Model(src)
    require(m.sha==meta['glb_sha256'],'stale shapes metadata')
    face=m.slots.index('AutoFace')
    panel={x['part']:x for x in meta['panels']}
    f=m.parts[face];n=meta['oral']['rim_vertices']
    p=m.attr(face,'POSITION').astype(float)*1000.
    tri=m.read(f['indices']).reshape(-1,3)
    labels=['LipRim','Vestibule','SecondBand','ThirdBand','CavityEnd','PerioralSkin','Teeth','Tongue']
    order=[]
    for k in ['LipRim','OralCavity','PerioralSkin','Teeth','Tongue']:
        item=panel[k]
        lo=item['offset']
        ids=np.flatnonzero((tri.min(1)>=lo)&(tri.max(1)<lo+item['vertices']))
        require(len(ids)==item['faces'],k+' panel mismatch')
        order.extend(ids)
    order=np.asarray(order)
    vt,t=np.unique(tri[order].ravel(),return_inverse=True)
    t=t.reshape(-1,3)
    p=p[vt]
    cuts=[2*n]*4+[panel['OralCavity']['faces']-6*n]+[panel[k]['faces'] for k in labels[5:]]
    code=np.repeat(np.arange(len(labels)),cuts)
    test=np.arange(6*n)
    delta={}
    for key in ['Joy','Angry','Sad','Surprise',*['Viseme_'+c for c in 'AIUEO'],'JawOpen','TongueUp']:
        idx=f['targets'][m.names.index(key)]['POSITION']
        delta[key]=m.read(idx)[vt].astype(float)*1000.
    states={key:{key:1.} for key in delta}
    states['JawTongue']={'JawOpen':1.,'TongueUp':1.}
    for k in 'AIUEO':
        states['Smile_'+k]={'Joy':.4,'Viseme_'+k:1.}
    # JoyMouth, etc. are exact copies on every oral vertex.
    for key in ['Joy','Angry','Sad','Surprise']:
        if key+'Mouth' not in m.names:continue
        target=f['targets'][m.names.index(key+'Mouth')]['POSITION']
        require(np.array_equal(delta[key],m.read(target)[vt].astype(float)*1000.),'mood decomposition differs')
    report=dict(source=src.name,sha256=m.sha,steps=steps,triangles=len(t),tested_bands=dict(zip(labels,cuts)),poses={})
    for label,basis in states.items():
        d=sum(g*delta[k] for k,g in basis.items())
        bad,areas=flagged(p,d,t[:8*n])
        for row in areas:
            row['band']=labels[code[row['id']]]
            row['id']=int(order[row['id']])
        focus=np.unique(np.r_[test,bad])
        i,j,lower,upper=candidates(p,d,t,focus)
        hits={};flagged_hits={}
        for s in np.linspace(0,1,steps):
            sel=(s>=lower)&(s<=upper)
            a=i[sel];b=j[sel]
            cur=p+s*d
            low,high=ranges(cur[t])
            kk=((high[a]>=low[b])&(high[b]>=low[a])).all(1)
            a=a[kk];b=b[kk]
            A=cur[t[a]];B=cur[t[b]]
            ok=strict(A,B)|strict(B,A)
            a=a[ok];b=b[ok]
            if not len(a):continue
            for who,mask in [(hits,np.ones(len(a),bool)),(flagged_hits,np.isin(a,bad)|np.isin(b,bad))]:
                if not mask.any():continue
                pair=code[a]*len(labels)+code[b]
                for h,nn in zip(*np.unique(pair[mask],return_counts=True)):
                    tag=labels[h//len(labels)]+' / '+labels[h%len(labels)]
                    rec=who.setdefault(tag,dict(max_pairs=0,samples=0,first=float(s),examples=[]))
                    rec['samples']+=1;rec['last']=float(s)
                    if nn>rec['max_pairs']:
                        rec['max_pairs']=int(nn);rec['peak_at']=float(s)
                        rec['examples']=order[np.c_[a,b][mask&(pair==h)][:4]].tolist()
        report['poses'][label]=dict(weights=basis,flags=areas,contacts=hits,flagged_contacts=flagged_hits)
        print(src.parent.name,label,len(bad),'flags',[(key,v['max_pairs']) for key,v in hits.items() if 'SecondBand' not in key], 'flagged hits',list(flagged_hits),flush=True)
    return report
def main():
    ap=argparse.ArgumentParser()
    ap.add_argument('--input',type=Path,nargs='+',required=True)
    ap.add_argument('--out',type=Path,required=True)
    ap.add_argument('--steps',type=int,default=51)
    args=ap.parse_args()
    assert args.steps>=2
    args.out.mkdir(parents=True,exist_ok=True)
    for path in args.input:
        tic=time.time()
        result=check(path,args.steps)
        dest=args.out/((path.name if path.is_dir() else path.parent.name)+'_corners.json')
        dest.write_text(json.dumps(result,indent=2),encoding='utf8')
        print('saved',dest,'seconds',round(time.time()-tic,1),flush=True)
if __name__=='__main__':main()
