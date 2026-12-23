"""An auxiliary visible iris estimate on light sclera. Does not alter the eye boundary."""
from segment import largest,fill,close
from scipy.optimize import least_squares
from project import save,dump
import numpy as np,cv2
def centers(im,labels,out):
    result={}
    b,g,r=cv2.split(im.astype('f4'))
    for index,k in [(2,'iris_R'),(3,'iris_L')]:
        eye=labels==index
        white=(b>188)&(b>=r-7)&(g>=r-12)
        if eye.sum()<100:continue
        raw=eye&~white
        size=np.sqrt(eye.sum())
        area=fill(largest(close(raw,.016*size)))
        if np.sum(area)<.12*eye.sum() or area.sum()>.92*eye.sum():continue
        # Keep the arc where the pigment touches the sclera. Ignore blink edge and eyelash shadow.
        Y,X=np.where(area)
        # Exclude white glints enclosed by the filled iris silhouette.
        # Only sclera outside that silhouette can support its outer edge.
        inner=cv2.dilate(np.uint8(white&eye&~area),np.ones((3,3),'u1'))
        edge=area & (inner>0)
        py,px=np.where(edge)
        sel=(py>np.quantile(Y,.22))&(py<np.quantile(Y,.97))
        if sel.sum()<size*.42:continue
        x,y=px[sel],py[sel]
        cx,cy,rad=least_squares(lambda a:np.hypot(x-a[0],y-a[1])-a[2],
                    [np.median(X),np.median(Y),np.sqrt(area.sum()/np.pi)],loss='soft_l1',f_scale=size*.019).x
        if not (.25<rad/size<.75):continue
        fit=np.zeros(eye.shape,'u1')
        cv2.circle(fit,(int(round(cx)),int(round(cy))),round(rad),255,-1)
        fit[~eye]=0
        result[k]={'center':[cx,cy],'radius':rad,'support':int(sel.sum()),'fit_median_residual_px':float(np.median(np.abs(np.hypot(x-cx,y-cy)-rad)))}
        save(out/'UV1'/(k+'.png'),fit)
    dump(out/'iris.json',result)
    return result
