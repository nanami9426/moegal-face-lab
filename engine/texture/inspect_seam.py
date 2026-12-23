"""Signal in fixed low-angle MToon renders, measured independently of the repair mask."""
import numpy as np
from pathlib import Path
import json,cv2,sys
from export.seam import localframe

def read(p):return json.loads(p.read_text(encoding='utf8'))
def evaluate(regions_dir,views):
    manifest=read(views/'render.json')
    center,dist=localframe(regions_dir)
    n=manifest['size']
    results={}
    for name,view in manifest['camera_parameters'].items():
        if not name.startswith('low_'):continue
        # Place a screen-space ROI below the projected neutral chin landmark,
        # using interocular spacing (D) for both axes. No UV repair data.
        X,Zm,Y=view['center']
        a,b=np.deg2rad([view['yaw'],view['pitch']])
        scale=n/view['span']
        right=np.array([np.cos(a),0,-np.sin(a)])
        up=np.array([-np.sin(b)*np.sin(a),np.cos(b),-np.sin(b)*np.cos(a)])
        offset=center-np.array([X,Y,-Zm])
        unit=dist*scale
        cx,cy=(n-1)/2+np.array([right@offset,-up@offset])*scale
        cx+=np.sin(a)*.6*unit
        x0,x1=np.clip(np.rint(cx+np.array([-.375,.375])*unit).astype(int),0,n)
        y0,y1=np.clip(np.rint(cy+np.array([.06,.47])*unit).astype(int),0,n)
        im=cv2.imread(str(views/(name+'.png')))
        assert im.shape[:2]==(n,n)
        # Dark ridge response in green (maximal under red line pigment).
        size=max(5,round(unit*.088)|1)
        kernel=cv2.getStructuringElement(cv2.MORPH_ELLIPSE,(size,size))
        ridge=cv2.morphologyEx(im[:,:,1],cv2.MORPH_BLACKHAT,kernel)[y0:y1,x0:x1]
        B,G,R=cv2.split(im[y0:y1,x0:x1].astype('f4'))
        raw=(ridge>=36)&(R-G>55)
        # Hair and a uniform collar can cross the original search window.
        # Close small gaps first so that actual thin red strokes remain testable.
        blue,green,red=cv2.split(im.astype('f4'))
        seed=(red>202)&(green>135)&(red-green>8)&(blue<green+15)
        support=cv2.morphologyEx(seed.astype('u1'),cv2.MORPH_CLOSE,kernel)
        border=max(1,round(size*.17))
        support=cv2.erode(support,np.ones((2*border+1,2*border+1),'u1'))[y0:y1,x0:x1]>0
        candidates=raw&support
        count,labels,stats,_=cv2.connectedComponentsWithStats(candidates.astype('u1'))
        results[name]=dict(roi_xyxy=[int(x0),int(y0),int(x1),int(y1)],kernel=size,raw_red_ridge_pixels=int(raw.sum()),
            skin_support_fraction=round(float(support.mean()),4),needs_manual_review=bool(support.mean()<.55),
            red_ridge_pixels=int(candidates.sum()),largest_component=int(stats[1:,4].max(initial=0)),
            ridge_p99=round(float(np.percentile(ridge,99)),2),ridge_max=int(ridge.max()),roi_pixels=int(ridge.size))
    if len(results)!=3:raise ValueError("Three low views required")
    return results
if __name__=='__main__':
    regions_dir=Path(sys.argv[1])
    print(json.dumps([evaluate(regions_dir,Path(p)) for p in sys.argv[2:]],indent=2))
