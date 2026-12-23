import numpy as np,cv2
from project import save

def extend(s,f,atlas,out,idx,patch):
    # Only vote on texels not seen on the frontal face. Protect the fringe by mesh membership.
    eligible=np.zeros(len(s.tri),bool);eligible[idx]=True
    added=np.zeros_like(atlas)
    details={}
    for yaw in (-45,45):
        bgr,aux=s.render(f,angle=yaw)
        t=aux[:,:,3].astype('i4')
        X=np.int32(aux[:,:,0]*s.w)%s.w
        Y=np.int32(aux[:,:,1]*s.h)%s.h
        lab=atlas[Y,X]
        b,g,r=cv2.split(bgr.astype('f4'))
        bare=eligible[t]&(t>=0)&(lab==0)
        # Reject background, pink skin and fine specular strands above the lash.
        white=(b>181)&(g>172)&(b>=r-6)&(g>=r-10)
        history={}
        for eye in (2,3):
            src=(lab==eye).astype('u1')
            if src.sum()<50:continue
            spread=np.sqrt(src.sum())
            dist=cv2.distanceTransform(1-src,cv2.DIST_L2,5)
            yy,xx=np.where(src)
            low,high=np.quantile(yy,[.015,.99])
            view=bare&white&(dist<.34*spread)&(np.arange(lab.shape[0])[:,None]>low)&(np.arange(lab.shape[0])[:,None]<high)
            count,m,st,_=cv2.connectedComponentsWithStats(view.astype('u1'))
            keep=np.zeros(count,bool)
            for j in np.flatnonzero(st[:,4]>.002*src.sum()):
                if j and dist[m==j].min()<max(4.,.04*spread):keep[j]=True
            ok=keep[m]
            added[Y[ok],X[ok]]=eye
            history[str(eye)]={'visible_extra_pixels':int(ok.sum()),'in_nonfront_triangles':int((ok&~patch[t]).sum())}
        details[str(yaw)]=history
    details['additional_uv0_texels']=int((added>0).sum())
    assert not ((added>0)&(atlas!=0)).any()
    save(out/'UV0'/'SideOnly.png',added)
    return added,details
