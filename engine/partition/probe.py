import numpy as np,cv2,sys
from pathlib import Path
from project import Scene,world,xy,save,read,dump

def zoom(s,obs,out):
    points=np.array(obs['points'])
    assert points.shape==(28,3)
    lo,hi=np.array(obs['bbox'][:4],float).reshape(2,2)
    center=world((hi+lo)/2,s.upper)
    span=(hi-lo).max()*s.upper['span']/s.upper['size']*1.4
    f=dict(center=np.round(center,4).tolist(),span=round(span,4),size=1536)
    im,buf=s.render(f)
    p=xy(world(points,s.upper),f)
    eye_dist=float(np.linalg.norm(p[11:17].mean(0)-p[17:23].mean(0)))
    assert 0.10*f['size']<eye_dist<.62*f['size']
    pz=[float(buf[round(y),round(x),2]) for x,y in p]
    f['pivotZ']=float(np.median(pz))
    dump(out/'frame.json',f)
    data=dict(pixels=p,peak=points[:,2],depth=pz,world_xy=world(p,f),eye_distance=eye_dist)
    dump(out/'features.json',data)
    save(out/'face.png',im)
    draw=im.copy()
    for i,(u,v) in enumerate(p.round().astype(int)):
        c=(115,255,235) if i<5 else (25,245,255) if i<=10 else (236,255,0) if i<23 else (125,75,240)
        cv2.circle(draw,(u,v),9,(40,30,40),-1,cv2.LINE_AA)
        cv2.circle(draw,(u,v),6,c,-1,cv2.LINE_AA)
    save(out/'keypoints.png',draw)
    return f,im,buf,data
if __name__=='__main__':
    s=Scene(sys.argv[1]);out=Path(sys.argv[3])
    f,im,buf,d=zoom(s,read(sys.argv[2]),out)
    np.save(out/'debug.npy',buf)
    print(f,d['eye_distance'])
