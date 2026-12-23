"""Character-specific moving eyelid textures. Source positions in FaceLab atlas coordinates.
The four independent strips occupy the top-right UV1 quadrant. No global eye template."""
import numpy as np,cv2
from PIL import Image
from scipy.ndimage import gaussian_filter1d,percentile_filter,gaussian_filter
N=1700
def blend(a,b,t):return a+(np.asarray(b)-a)*np.clip(t,0,1)[...,None]
def smooth(v):
    v=np.clip(v,0,1);return v*v*(3-2*v)
def generate(tex,side,W,eye,upper,x,rim,t,t0,h):
    x=x.ravel();rim=rim.ravel()
    size=696 if upper else 232
    dx=2222;dy=24+('RL'.index(side))*1024+(0 if upper else 744)
    uv=np.stack(np.broadcast_arrays(dx+.5+(N-1)*(t[None,:]-t[0])/(t[-1]-t[0]),dy+.5+t0*(size-1)),axis=-1)/4096
    u=np.linspace(t[0],t[-1],N,dtype='f4')
    v=np.linspace(0,.69 if upper else .21,size,dtype='f4')[:,None]
    Y=np.interp(u,t,rim)[None,:] + h*(-v if upper else v)
    X=np.interp(u,t,x)[None,:]
    def sample(im):
        sc=im.width/W
        xx,yy=np.broadcast_arrays((X+.5)*sc-.5,(Y+.5)*sc-.5)
        x0,y0=int(xx.min())-4,int(yy.min())-4
        a=np.asarray(im.crop((x0,y0,int(xx.max())+5,int(yy.max())+5)))
        return cv2.remap(a,(xx-x0).astype('f4'),(yy-y0).astype('f4'),cv2.INTER_CUBIC,borderMode=cv2.BORDER_REPLICATE).astype('f4')
    skin=sample(Image.open(tex/'Skin.png').convert('RGB'))
    def layer(k):return sample(Image.open(tex/'layers'/(side+'_'+k+'.png')).convert('RGBA'))
    ink=np.array(eye['lash'],dtype='f4')
    src=layer(('upper' if upper else 'lower')+'_lash')
    a=src[...,3]/255.
    # Recover a continuous stroke at the boundary where the mask was antialiased.
    # Never stretch lower ink into the outer tip of the other panel.
    def kernel(y,s):return np.exp(-.5*((v-y)/s)**2)
    def taper(lo,hi,q=.58):return np.sin(np.pi*np.clip((u-lo)/(hi-lo),0,1)).clip(0)**q
    if upper:
        fold=layer('crease')
        far=np.max(v*(a>.50),axis=0)
        body=gaussian_filter1d(percentile_filter(far,33,size=77),14)
        core=smooth((u+.03)/.07)*smooth((1.02-u)/.06)
        under=kernel(.001,.0055)*core
        img=blend(skin,ink,.13*kernel(body+.007,.030)*taper(.012,.99))
        # Read the original crease profile, regularise its arc and anchor it to
        # the lash bed; preserve its original hue and the subject's arch.
        fa=fold[...,3]/255.
        m=fa.max(axis=0)>.14
        target=body+.115
        if m.sum()>N*.14:
            vv=(v*fa**2).sum(axis=0)/(np.sum(fa**2,axis=0)+1.e-6)
            line=np.interp(u,u[m],vv[m])
            target=.53*target+.47*line
            fold_tint=fold[:,:,:3][fa>max(.14,fa.max()*.82)].mean(axis=0)
        else:fold_tint=ink*.55+np.array([106,84,78])
        # Dampen local peaks from individual filaments. Keep a separate,
        # tapered fold above the lash instead of a second full lash line.
        center=gaussian_filter1d(np.clip(target,.215,.435),74)
        gate=taper(.074,.947,.76)
        tint=.54*ink+.46*fold_tint
        img=blend(img,tint,gate*(.65*kernel(center,.0022+.0060*gate)+.105*kernel(center-.018,.018)))
        img=blend(img,ink,.46*under)
        img=blend(img,src[:,:,:3],a)
        # Add a few tapered curved accents adjacent to measured lash roots.
        # Coordinates are fractions of each moving lid. Avoid the central highlight.
        for j,(start,span,height,width) in enumerate([(.056,.043,.047,.006),(.187,.048,.076,.006),(.274,.037,.050,.004),(.841,.074,.027,.004)]):
            d=1 if j==3 else -1
            root=np.interp(start,u,body)-.030
            if root<.02:continue
            z=(u-start)/(d*span)
            f=np.clip(z,0,1)
            line=root+(height+.026)*(1.34*f-.34*f*f) if j!=3 else root+.014-.068*f
            width2=.0012+width*(1.-f**1.7)
            amount=smooth(z/.18)*smooth((1-z)/.28)
            img=blend(img,ink*.96,kernel(line,width2)*amount*(.84 if j<3 else .58))
        # Hairline glint on the ink and fine contour below it, confined by alpha.
        img=blend(img,ink*.70+np.array([103,72,67]),.26*a*kernel(.70*body,.008)*taper(.145,.515))
        img=blend(img,ink*.62,.23*a*kernel(.017,.016)*taper(.035,.946))
        stats=dict(crease_source=bool(m.sum()>N*.14),crease_height=float(center[N//2]),ridge_gap=float((center-body)[N//2]))
    else:
        # A restrained lower line tracks the actual aperture. Isolate the outer
        # lashes so the compressed panel cannot print spikes below a closed eye.
        gate=taper(.04,.946)
        a=a*smooth((u+.082)/.068)*smooth((1.01-u)/.04)
        a*=smooth((.183-v)/.030)
        # Fill the short overlap on the outer wing in lash colour, fading at 
        # both ends. The lower strip contracts into the upper lash on blink.
        corner=smooth((u+.032)/.017)*smooth((.015-u)/.020)
        joint=corner*smooth((.081-v)/.059)
        img=blend(skin,src[:,:,:3],a*.965)
        img=blend(img,ink,joint*.985)
        img=blend(img,ink,.54*kernel(.001,.003+.004*gate)*gate)
        for start,length in [(.108,.018),(.171,.013)]:
            z=(start-u)/.018;gate2=smooth(z/.24)*smooth((1-z)/.52)
            img=blend(img,ink,.55*kernel(.002+length*z,.0035)*gate2)
        stats={}
    strip=np.uint8(np.clip(np.rint(img),0,255))
    return uv,(Image.fromarray(np.pad(strip,((14,14),(14,14),(0,0)),mode='edge')),(dx-14,dy-14)),stats
