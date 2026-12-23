"""Generate editable anime eyes from the fitted facial regions. Geometry is expressed in the measured local eye frame.
R/L always mean the character's anatomical side, looking out from the model.
"""
from pathlib import Path
import xml.etree.ElementTree as ET
import base64,sys,cv2,numpy as np,resvg_py
from sample import measure,read,write
from scipy.interpolate import PchipInterpolator
def num(v):return ('%.3f'%float(v)).rstrip('0').rstrip('.')
def mix(a,b,t):return (1.-t)*np.asarray(a)+t*np.asarray(b)
def color(c):return '#%02x%02x%02x'%tuple(np.clip(np.rint(c),0,255).astype(int))
def path(p,close=True):
    return 'M'+' L'.join(num(x)+' '+num(y) for x,y in p)+('Z' if close else '')
def polygon(points,col,a=1):
    fill=col if isinstance(col,str) else color(col)
    return f'<path d="{path(points)}" fill="{fill}" opacity="{num(a)}"/>'
def ellipse(x,y,rx,ry,c,a=1,rot=0):
    fill=c if isinstance(c,str) else color(c)
    return f'<ellipse cx="{num(x)}" cy="{num(y)}" rx="{num(rx)}" ry="{num(ry)}" transform="rotate({num(rot)} {num(x)} {num(y)})" fill="{fill}" opacity="{num(a)}"/>'
def gradient(key,stops):
    return f'<linearGradient id="{key}" x1="0" x2="0" y1="0" y2="1">'+''.join(f'<stop offset="{num(t)}" stop-color="{color(c)}"/>' for t,c in stops)+'</linearGradient>'
def strip(x,top,bottom):
    return np.vstack((np.c_[x,top],np.c_[x,bottom][::-1]))
def ribbon(x,y,width,c,a=1):
    return polygon(strip(x,y-width/2,y+width/2),c,a)
def line(data,side):
    z=np.linspace(-.5,.5,90)
    x=data['mid']+z*data['span']
    y=np.polyval(data['poly'],z)
    strength=np.maximum(0,1-(2*z)**2)
    if side is None:
        width=data['width']*(.65+.32*(2*z)**2)*strength**.25
        return ribbon(x,y+width*.5,width*1.6,data['rgb'],.11)+ribbon(x,y,width,data['rgb'])
    u=z*(1 if side==0 else -1)
    width=data['width']*(.52+.23*np.exp(-((u-.16)/.22)**2))*strength**.49
    return ribbon(x,y+width*.4,width*1.48,data['rgb'],.16)+ribbon(x,y,width,data['rgb'],.94)

def group(key,content,attrs=''):
    return f'<g id="{key}" {attrs}>{content}</g>'

def arc(x,y,rx,ry,start,end,width,c,a=1):
    """A crescent with two fine tips, width as a fraction of the radii."""
    z=np.linspace(0,1,61)
    phi=np.deg2rad(start+(end-start)*z)
    def points(r):
        return np.c_[x+rx*r*np.cos(phi),y+ry*r*np.sin(phi)]
    return polygon(np.vstack([points(1),points(1-width*np.sin(z*np.pi)**.62)[::-1]]),c,a)

def wedge(x,y,rx,ry,angle,half,inner,outer,c,a=1):
    """Small tapered shard in the iris fibre field."""
    theta=np.deg2rad(angle+half*np.array([-1.,-.4,.45,1.,.25]))
    r=np.array([outer-.048,outer,outer-.025,outer-.11,inner])
    return polygon(np.c_[x+rx*np.cos(theta)*r,y+ry*np.sin(theta)*r],c,a)

def soft_line(x,y,width,c,a=1):
    """Tapered stroke normal to the contour, including steep outer corners."""
    dx,dy=np.gradient(x),np.gradient(y)
    mag=np.maximum(1.e-6,np.hypot(dx,dy))
    nx,ny=-dy/mag*width*.5, dx/mag*width*.5
    return polygon(np.vstack([np.c_[x-nx,y-ny],np.c_[x+nx,y+ny][::-1]]),c,a)

def eye(e,other,k,skin,gaze,blink):
    """Return defs, per-layer SVG fragments, and an iris group clip for one eye."""
    w,t,sg=e['span'],e['thickness'],e['direction']
    x0=e['origin']
    outline=np.asarray(e['outline'])
    h=e['height']
    radius=e['rad']
    other_rad=other['rad']
    def X(u): return x0+sg*w*np.asarray(u)
    def Y(u): return np.polyval(e['top'],u)
    bands=mix(e['bands'],other['bands'],.28)
    rim=mix(e['rim'],other['rim'],.20)
    white=np.full(3,255.)
    c=mix(e['lash'],bands[0],.31)
    base=e['sclera']
    # The fitted eye outline determines the measured extremes. The lower contour is
    # regularised using a fitted pair of superelliptic lobes to remove kinks.
    a=1.068   # extra coverage at the steep inner wall in UV1
    low=np.quantile(outline[:,1],.975)
    bottom=outline[:,1] > low-.048*h
    m=np.clip(np.median((outline[bottom,0]-x0)*sg/w),.43,.68)
    def closed(u):
        z=np.clip(u/a,0.,1.)
        corner=mix(Y(0),Y(a),z)
        return corner+h*(.132+.175*np.sin(z*np.pi))
    def outer_height(u):
        return .052*h*(np.clip(1-u/.42,0.,1.))**2
    def top(u):
        return mix(Y(np.maximum(0,u))+outer_height(u),closed(u),blink)
    def lower(u):
        u=np.clip(u,0,a)
        edge=np.where(u<m,Y(0)+outer_height(0),Y(a))
        shape=np.where(u<m,1-np.maximum(0,1-u/m)**2.75,
                       1-np.maximum(0,(u-m)/(a-m))**2.9)
        amount=np.maximum(0,shape)**np.where(u<m,.54,.55)
        return mix(mix(edge,low,amount),closed(u),blink)
    ref=e.get('ref_shape')
    if ref:
        from refshape import bounds
        fitted_top,fitted_low,closed,fold_delta=bounds(e)
        def top(u):return mix(fitted_top(u),closed(u),blink)
        def lower(u):return mix(fitted_low(u),closed(u),blink)
        a=1.
    # Densify both corners to avoid facets in the clip silhouette.
    u=.5*a*(1-np.cos(np.linspace(0,np.pi,142)))
    opening=strip(X(u),top(u),lower(u))
    key=lambda name: k+'_'+name
    fill=lambda name: 'url(#'+key(name)+')'
    defs=[]
    def grad(name,stops):
        defs.append(gradient(key(name),stops))
        return fill(name)
    mask=polygon(opening,'#ffffff') if blink<1 else ''
    defs.append('<clipPath id="'+key('aperture')+'">'+mask+'</clipPath>')
    shades=grad('white_tone',[(0,mix(base,rim,.10)),(.44,base),(1,mix(base,white,.83))])
    sclera=polygon(opening,shades) if blink<1 else ''
    # Preserve disparity and glint offsets inferred from the character.
    # Only damp noise in vertical alignment, applying a common translation
    # to the whole iris cluster including the hidden area under both lids.
    cx,cy=e['center']
    offset=cy-np.min(outline[:,1])
    peer=other['center'][1]-np.min(np.asarray(other['outline'])[:,1])
    if not ref:cy-=.38*(offset-peer)+.036*radius
    cx+=gaze[0]*radius
    cy+=gaze[1]*radius
    rx,ry=radius*.942,radius*1.049
    if ref:rx,ry=radius*.986,radius*1.054
    iris_tone=grad('pigment',[(0,mix(c,bands[0],.68)),(.25,mix(bands[0],bands[2],.15)),
        (.43,mix(bands[1],bands[2],.35)),(.60,mix(bands[2],bands[3],.51)),
        (.77,mix(bands[3],bands[4],.24)),(1,bands[5])])
    rim_tone=grad('limbus',[(0,mix(c,rim,.6)),(.52,rim),(.86,mix(rim,bands[1],.41)),
        (1,mix(rim,bands[3],.43))])
    iris=ellipse(cx,cy,rx,ry,rim_tone)+ellipse(cx,cy,.926*rx,.939*ry,iris_tone)
    # The peach lower window, reflected side arcs and short irregular rays
    # keep legibility at head scale without embossing the entire iris.
    pearl=mix(white,bands[5],.84)
    arc_u=np.linspace(-1,1,93)
    inner_edge=cy+ry*(.295+.361*abs(arc_u)**1.38)
    if ref:inner_edge=cy+ry*(.295+.361*(1-np.sqrt(np.maximum(0,1-arc_u**2))))
    outer_edge=cy+ry*(.919-.263*arc_u**2)
    inner=polygon(strip(cx+.56*rx*arc_u,inner_edge,outer_edge),pearl,.70)
    inner+=polygon(strip(cx+.47*rx*arc_u,inner_edge+.064*ry,
                         outer_edge+.064*ry),mix(white,bands[5],.61),.29)
    inner+=arc(cx,cy,.91*rx,.932*ry,39,141,.074,pearl,.82)
    for direction in (-1,1):
        def phi(angle):return angle if direction>0 else 180-angle
        inner+=arc(cx,cy,.85*rx,.761*ry,phi(-12),phi(51),.25,bands[2],.43)
        inner+=arc(cx,cy,.82*rx,.762*ry,phi(-11),phi(48),.044,pearl,.48)
        inner+=arc(cx,cy,.67*rx,.606*ry,phi(-6),phi(45),.047,pearl,.31)
        for ang,d,tr,clr,op in [(5,.37,.78,bands[0],.15),(20,.36,.82,bands[2],.35),
                (30,.30,.79,pearl,.46),(45,.36,.86,bands[1],.11)]:
            inner+=wedge(cx,cy,rx,ry,phi(ang),4.8,d,tr,clr,op)
        inner+=ellipse(cx+direction*.738*rx,cy+.331*ry,.034*rx,.026*ry,pearl,.53,direction*34)
    # Soften the pupil edge into a dark-brown collarette. A light arc over
    # the pupil uses the measured secondary glint when present.
    delta=(np.asarray(e['pupil'])-np.asarray(e['center']))/radius
    # Preserve common gaze. Dampen inconsistent height within the two irises.
    paired=(other['pupil'][1]-other['center'][1])/other_rad
    local=delta[1]
    if abs(local-paired)>.08:
        local=.55*local+.45*paired
    px=cx+rx*delta[0];py=cy+ry*(local+np.clip(-.55*min(local,0),0,.119))
    pr=e['pupil_radius']*.93
    pupil_ink=mix(e['pupil_rgb'],bands[1],.44)
    pupil_tone=grad('pupil_ink',[(0,mix(pupil_ink,rim,.39)),(.62,pupil_ink),(1,mix(pupil_ink,bands[2],.35))])
    pupil=ellipse(px,py,pr*1.2,pr*1.39,bands[1],.24)
    pupil+=ellipse(px,py,pr*.94,pr*1.187,pupil_tone)
    pupil+=arc(px,py,pr*1.01,pr*1.22,16,163,.078,bands[4],.55)
    glints=''
    for j,spot in enumerate(e['glints']):
        delta=(np.asarray(spot['pos'])-np.asarray(e['center']))/radius
        rr=spot['r']/radius
        if len(other['glints'])>j:
            alt=other['glints'][j]
            rr=.55*rr+.45*(alt['r']/other_rad)
            # Glints share one light source, on the same screen side of each eye.
            relative=(np.asarray(alt['pos'])-np.asarray(other['center']))/other_rad
            if np.linalg.norm(relative-delta)<.38:delta=mix(delta,relative,.39)
        gl=mix(spot['rgb'],white,.68)
        if j==0:
            rr=np.clip(rr,.09,.182)*radius
            x=cx+rx*delta[0]
            y=cy+ry*max(delta[1],-.53)
            glints+=ellipse(x,y,rr*1.68,rr*1.33,gl,.082,-11)
            glints+=ellipse(x,y,rr*1.37,rr*1.09,gl,.20,-11)
            glints+=ellipse(x,y,rr*1.235,rr*.965,gl,.99,-11)
        else:
            glints+=arc(px,py,pr*1.069,pr*1.255,166,270,.166,gl,.79)
            glints+=ellipse(px-.166*pr,py-1.157*pr,.176*pr,.106*pr,gl,.96,38)
    glints+=ellipse(cx+.522*rx,cy+.247*ry,rx*.079,ry*.043,mix(white,bands[5],.26),.88,29)
    glints+=ellipse(cx+.675*rx,cy+.372*ry,rx*.026,ry*.027,white,.92)
    # The shadow sits behind the moving iris so it never cuts a highlight.
    upper=top(u)
    shade=polygon(strip(X(u),upper,upper+(lower(u)-upper)*.192),
                  mix(rim,base,.28),.161) if blink<1 else ''
    # PCHIP keeps the width nonnegative and pointed at the tips.
    knots=[-.202,-.115,-.04,0,.15,.39,.6,.76,.9,1.,1.082]
    high=[-.024,.146,.446,.57,.683,.714,.693,.662,.548,.31,.03]
    under=[-.024,-.105,-.115,-.10,-.047,-.026,-.016,-.013,-.032,-.018,.03]
    u=np.linspace(knots[0],knots[-1],176)
    lid_t=t*(1-.56*blink)
    mid=top(u)-w*np.maximum(0,-u)*(.062+.19*blink)
    hi=mid-lid_t*PchipInterpolator(knots,high)(u)
    lo=mid-lid_t*PchipInterpolator(knots,under)(u)
    lash_tone=grad('lash_ink',[(0,c),(.55,mix(c,bands[0],.44)),(1,mix(c,bands[1],.76))])
    lash=polygon(strip(X(u),hi,lo),lash_tone)
    # A narrow, warm broken reflection and a pair of swept lash tips.
    for l,r in [(.025,.364),(.378,.846)]:
        uu=np.linspace(l,r,66)
        vv=np.interp(uu,u,hi)*.58+np.interp(uu,u,lo)*.42
        wid=lid_t*.29*np.sin(np.linspace(0,np.pi,len(uu)))**.56
        lash+=ribbon(X(uu),vv,wid,bands[2],.23)
    for loc,length,rise in [(.089,.111,.491),(.184,.078,.324)]:
        x=X(loc);y=np.interp(loc,u,hi)+lid_t*.157
        dx=sg*w*length;dy=t*rise*(1-.36*blink)
        lash=f'<path d="M{num(x)} {num(y)} q{num(-dx*.64)} {num(-dy*.14)} {num(-dx)} {num(-dy)} q{num(dx*.22)} {num(1.14*dy)} {num(dx*.67)} {num(1.39*dy)} Z" fill="{color(c)}"/>'+lash
    # Secondary inner taper follows the measured tangential direction.
    uu=np.linspace(.763,1.032,65)
    vv=np.interp(uu,u,hi)-lid_t*(uu-.837)*1.26*(1-blink)
    ww=lid_t*.182*np.sin(np.linspace(0,np.pi,len(uu)))**.61*(1-blink)
    lash+=ribbon(X(uu),vv,ww,mix(c,bands[1],.24),.93)
    q=np.linspace(0,1,96)
    u=.187*q**1.75
    outer=soft_line(X(u),lower(u),t*.34*(1-q**1.73)**1.47*(1-blink),mix(c,bands[1],.19),.99)
    u=.08+q*.89
    outer+=soft_line(X(u),lower(u),
        t*.035*np.sin(np.pi*q)*(1-blink),mix(c,skin,.41),.71)
    # Crease follows the lid at a fraction of the blink distance.
    crease=''
    if e['fold'] is not None:
        u=np.linspace(.11,.972,90)
        curve=mix(Y(u),closed(u),blink*.52)-e['fold']*(.72+.194*np.sin(u*np.pi))*(1-.2*blink)
        width=t*.074*np.sin(np.linspace(0,np.pi,len(u)))**.58
        pigment=mix(c,skin,.547)
        crease=ribbon(X(u),curve+width*.88,width*2.38,pigment,.19*(1-blink*.75))
        crease+=ribbon(X(u),curve,width,pigment,.90*(1-blink*.75))
    if ref:
        from refshape import ink_profile
        lash,outer,crease=ink_profile(e,top,lower,X,c,bands,rim,skin,blink)
    raw=dict(mask=mask,sclera=sclera,lid_shadow=shade,iris=iris,iris_detail=inner,pupil=pupil,
             highlights=glints,lower_lash=outer,upper_lash=lash,crease=crease)
    moving=['iris','iris_detail','pupil','highlights']
    clipped=moving
    def group_layer(name): return group(key(name),raw[name])
    ink=group_layer('sclera')+group_layer('lid_shadow')
    iris_content=group(key('gaze'),''.join(group_layer(name) for name in moving))
    ink+=group(key('visible'),iris_content,
               'clip-path="'+fill('aperture')+'"'+(' opacity="0"' if blink>=1 else ''))
    ink+=''.join(group_layer(name) for name in ['lower_lash','upper_lash','crease'])
    meta=dict(mask=key('mask'),moving=[key(n) for n in moving],clip=[key(n) for n in clipped],
              center=[cx,cy],radius=radius,blink=blink)
    if ref:
        u=np.linspace(-.26,1.16,769)
        meta['runtime']=dict(x=X(u),upper=fitted_top(u),lower=fitted_low(u),closed=closed(u),fold_delta=fold_delta(u))
    return ''.join(defs),group(key('eye'),ink),{key(n):v for n,v in raw.items()},meta


def other_layers(data):
    """Export facial strokes as separate, named layers."""
    a=data['skin'];parts={}
    for i,brow in enumerate(data['brows']): parts['RL'[i]+'_brow']=line(brow,i)
    parts['mouth']=line(data['mouth'],None)
    n=a['nose']
    if n:
        t=np.linspace(-1,1,51)
        xx=n['x']+n['w']*(1.13*t-.4*t*t)
        yy=n['y']+t*n['h']*.44
        h=n['w']*1.18*(1-t*t)**.55
        pts=np.vstack((np.c_[xx-h*.5,yy],np.c_[xx+h*.5,yy][::-1]))
        parts['nose']=polygon(pts,mix(n['rgb'],data['mouth']['rgb'],.16))
    for cheek in a['cheeks']:
        w=cheek['width'];cx,cy=cheek['center']
        key=('R' if cx<data['mouth']['mid'] else 'L')+'_blush'
        slope=np.clip((cheek['slope']+2*np.mean([ch['slope'] for ch in a['cheeks']]))*.73,-.53,.53)
        parts[key]=''
        for i in range(-3,4):
            hh=.068*w*(1-.28*(i/3)**2)
            xx=cx+i*.089*w
            linecolor=mix(data['mouth']['rgb'],a['tone'],.28)
            parts[key]+=ellipse(xx,cy,.0063*w,hh,linecolor,.31,np.degrees(-np.arctan(slope)))
    if a['accents']:
        best=max(a['accents'],key=lambda a:a['strength'])
        pigment=mix(best['rgb'],data['eyes'][0]['lash'],.70)
        parts['beauty_spot']=ellipse(*best['pos'],best['r']*1.45,best['r']*1.18,pigment,.96,12)
    return parts

def build_layers(data, gaze=(0.,0.), blink=0.):
    gaze=np.asarray(gaze,dtype=float)
    blink=np.broadcast_to(np.asarray(blink,dtype=float),(2,))
    if gaze.shape!=(2,) or not np.isfinite(gaze).all() or np.any(abs(gaze)>1):
        raise ValueError('gaze must be (dx,dy) in [-1,1], measured in iris radii')
    if not np.isfinite(blink).all() or np.any((blink<0)|(blink>1)):
        raise ValueError('blink must be 0..1 or (right,left)')
    defs=[];parts=[];layers={};eyes={}
    for i,k in enumerate('RL'):
        d,p,l,m=eye(data['eyes'][i],data['eyes'][1-i],k,data['skin']['tone'],gaze,blink[i])
        defs.append(d);parts.append(p);layers.update(l);eyes[k]=m
    other=other_layers(data)
    for name,body in other.items():parts.append(group(name,body))
    layers.update(other)
    # Mask layers are controls and are never drawn over the face.
    order=[k for k in layers if not k.endswith('_mask')]
    manifest=dict(version=1,side='anatomical R = screen left, L = screen right',
                  gaze=gaze,coordinate_system='Partition pixel centres, x right, y down',
                  alpha='straight RGBA, source-over in sRGB',order=order,eyes=eyes,
                  instructions='Composite each eye clip list as one group, multiply group alpha by the mask alpha, then place it over the sclera. Move only the moving sub-group.')
    return '<defs>'+''.join(defs)+'</defs>',''.join(parts),layers,manifest

def draw(data,gaze=(0.,0.),blink=0.):
    defs,ink,_,_=build_layers(data,gaze,blink)
    return defs+ink

def raster(svg):
    return resvg_py.svg_to_bytes(svg_string=svg,skip_system_fonts=True)

def layer_bounds(body,n):
    """Exact control hull of our filled polygons, relative quadratics and ellipses.
    New primitives or transforms fall back to a full render.
    """
    boxes=[]
    for shape in ET.fromstring('<svg>'+body+'</svg>'):
        s=shape.attrib
        if 'stroke' in s: return None
        if shape.tag=='ellipse':
            cx,cy=float(s['cx']),float(s['cy'])
            r=max(float(s['rx']),float(s['ry']))
            boxes.extend([(cx-r,cy-r),(cx+r,cy+r)])
        elif shape.tag=='path' and 'transform' not in s:
            d=s['d']
            if not d.startswith('M') or set(d)-set('0123456789.- MLqZ'):
                return None
            lines,*arcs=d[1:].rstrip('Z').split('q')
            xy=np.fromstring(lines.replace('L',' '),dtype=float,sep=' ').reshape(-1,2)
            boxes.extend([xy.min(0),xy.max(0)])
            last=xy[-1]
            for arcdata in arcs:
                segment=np.fromstring(arcdata,dtype=float,sep=' ').reshape(2,2)+last
                boxes.extend(segment)
                last=segment[1]
        else:
            return None
    if not boxes:return (0,0,1,1)
    p=np.asarray(boxes)
    x,y=np.floor(p.min(0)-4).astype(int).clip(0,n)
    x1,y1=np.ceil(p.max(0)+4).astype(int).clip(0,n)
    return (x,y,x1,y1) if x1>x and y1>y else None

def write_layers(folder,n,header,defs,layers,manifest):
    """Rasterise sparse content locally and keep all PNGs on the full UV1 canvas."""
    folder.mkdir(exist_ok=True)
    canvas=np.zeros((2*n,2*n,4),'u1')
    for name,body in layers.items():
        dst=folder/(name+'.png')
        bounds=layer_bounds(body,n)
        if bounds is not None:
            x,y,x1,y1=bounds
            w,h=x1-x,y1-y
            head=f'<svg xmlns="http://www.w3.org/2000/svg" width="{2*w}" height="{2*h}" viewBox="{x-.5} {y-.5} {w} {h}">'
            payload=raster(head+defs+body+'</svg>')
            tile=cv2.imdecode(np.frombuffer(payload,'u1'),cv2.IMREAD_UNCHANGED)
            if not (tile[[0,-1],:,3].any() or tile[:,[0,-1],3].any()):
                area=canvas[2*y:2*y1,2*x:2*x1]
                area[:]=tile
                dst.write_bytes(cv2.imencode('.png',canvas)[1].tobytes())
                area.fill(0)
                continue
        dst.write_bytes(raster(header+defs+body+'</svg>'))
    manifest.update(canvas_px=[2*n,2*n],viewBox=[-.5,-.5,n,n],files={k:k+'.png' for k in layers})
    write(folder/'manifest.json',manifest)

def generate(regions_dir,out,gaze=(0.,0.),blink=0.,*,skin_hook=None,export_layers=True):
    regions_dir,out=Path(regions_dir),Path(out)
    out.mkdir(exist_ok=True,parents=True)
    lab=cv2.imread(str(regions_dir/'labels.png'),0)
    im=cv2.imread(str(regions_dir/'exposed.png'))[:,:,::-1].copy()
    d=read(regions_dir/'features.json');iris=read(regions_dir/'iris.json')
    if set(iris)!={'iris_R','iris_L'}:raise ValueError('Two iris detections required')
    for j in range(1,9):
        if (lab==j).sum()<10:raise ValueError('Incomplete region '+str(j))
    n=lab.shape[0];assert lab.shape==(n,n) and im.shape==(n,n,3)
    skin,data=measure(im,lab,d,iris)
    import os
    if os.environ.get('FACE_DRAWING'):
        from refshape import fit
        fit(data,Path(os.environ['FACE_DRAWING']),out/'ref_fit.json')
    if skin_hook is not None:skin=skin_hook(skin,data,im,lab,d,iris)
    write(out/'parameters.json',data)
    png=cv2.imencode('.png',skin[:,:,::-1])[1].tobytes()
    (out/'Skin.png').write_bytes(png)
    base='<image x="-.5" y="-.5" width="'+str(n)+'" height="'+str(n)+'" xlink:href="data:image/png;base64,'+base64.b64encode(png).decode()+'"/>'
    header=f'<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" width="{2*n}" height="{2*n}" viewBox="-.5 -.5 {n} {n}">'
    defs,ink,layers,manifest=build_layers(data,gaze,blink)
    for name,svg in [('Features',header+defs+ink+'</svg>'),('Face',header+base+defs+ink+'</svg>')]:
        (out/(name+'.svg')).write_text(svg,encoding='utf8')
        (out/(name+'.png')).write_bytes(raster(svg))
    if export_layers:
        write_layers(out/'layers',n,header,defs,layers,manifest)
    return data

if __name__=='__main__':
    import argparse
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('partition',type=Path)
    p.add_argument('out',type=Path)
    p.add_argument('--gaze',nargs=2,type=float,default=(0.,0.))
    p.add_argument('--blink',nargs=2,type=float,default=(0.,0.),metavar=('RIGHT','LEFT'))
    p.add_argument('--no-layers',action='store_true')
    args=p.parse_args()
    generate(args.partition,args.out,gaze=args.gaze,blink=args.blink,export_layers=not args.no_layers)


