"""Fit an upright A-pose character to a 23-joint FK graph using this mesh only."""
from pathlib import Path
import argparse, hashlib, json, sys
import numpy as np
from scipy.sparse import coo_matrix, csgraph
from scipy.spatial.transform import Rotation
sys.dont_write_bytecode=True
HERE=Path(__file__).resolve().parent
LIB=HERE
sys.path.insert(0,str(LIB))
from build import Model

SIDES=[(1,'L'),(-1,'R')]

def check(condition,message):
    if not condition: raise ValueError(message)

def unit(v):
    norm=np.linalg.norm(v)
    check(norm>1.e-7,'Unresolved axis')
    return v/norm

def smooth(a,b,t):
    f=np.clip((t-a)/(b-a),0.,1.)
    return f*f*(3.-2.*f)

def project(p,a,b):
    return np.sum((p-a)*unit(b-a),axis=1)

def key(v):
    return np.ascontiguousarray(v,dtype='<f4').view(np.dtype((np.void, 12))).ravel()

def geometry(model):
    pos=model.vertices(0,'POSITION')
    ids=np.unique(model.triangles(0))
    k,idx,inv=np.unique(key(pos[ids]),return_index=True,return_inverse=True)
    raw=pos[ids[idx]]
    index=np.zeros(len(pos),'i4')
    index[ids]=inv.ravel().astype('i4')
    tri=index[model.triangles(0)]
    a,b=tri.ravel(),np.roll(tri,-1,axis=1).ravel()
    adjacency=coo_matrix((np.ones(len(a),'f4'),(a,b)),shape=(len(raw),len(raw))).tocsr()
    adjacency+=adjacency.T
    adjacency.data.fill(1.)
    check(adjacency.indptr[-1]>0,'Empty topology')
    check(np.min(np.diff(adjacency.indptr))>0,'Isolated points')
    lo,hi=raw.min(0),raw.max(0)
    height=float(hi[1]-lo[1])
    offset=np.array([(lo[0]+hi[0])/2,lo[1],0],'f4')
    p=(raw-offset)/height
    check(.3<np.ptp(p[:,0])<.8 and np.ptp(p[:,2])<.5,'Expected upright, front +Z, arms lowered')
    return p,k,adjacency,height,offset

def middle(v,trim=3.):
    return np.percentile(v,[trim,100.-trim],axis=0).mean(0)

def slab(p,y,d=.004):
    v=p[np.abs(p[:,1]-y)<d]
    check(len(v)>10,'Insufficient section')
    out=middle(v)
    out[1]=y
    return out

def below(p,graph,h):
    mask=p[:,1]<h
    _,components=csgraph.connected_components(graph[mask][:,mask],directed=False)
    labels=np.full(len(p),-1,'i4')
    labels[mask]=components
    return labels

def split_height(p,graph,pair,lo,hi):
    # First elevation at which the two distal sheets have a path through the torso.
    for j in range(8):
        mid=(lo+hi)*.5
        labels=below(p,graph,mid)
        if len(np.unique(labels[pair]))!=len(pair): hi=mid
        else: lo=mid
    labels=below(p,graph,lo)
    check(len(np.unique(labels[pair]))==len(pair) and np.min(labels[pair])>=0,'Limb segmentation ambiguous')
    return lo,labels

def detect(p,graph):
    x,y,z=p.T
    # The two feet and two outstretched hands furnish independent seeds.
    arm_seed=[np.argmax(sign*x*np.logical_and(y>.34,y<.74)) for sign,_ in SIDES]
    leg_seed=[np.argmin(np.where(sign*x>0,y,2)) for sign,_ in SIDES]
    check(max(y[arm_seed])<.60,'Expected lowered hands')
    arm_h,arm_label=split_height(p,graph,arm_seed+[leg_seed[0]],.60,.78)

    arms=[arm_label==arm_label[i] for i in arm_seed]

    # Exclude the skirt if one thigh touches it slightly before the other.
    # Detect the first central sheet between the inner thighs, above the knees.
    hem=float(np.min(y[(np.abs(x)<.0025)&(y>.30)]))
    hem_seed=np.argmin(np.where((np.abs(x)<.0025)&(y>.30),y,2.))
    leg_h,leg_label=split_height(p,graph,leg_seed+[hem_seed],hem+.002,hem+.12)
    leg_h=min(leg_h,hem+.06)
    leg_label=below(p,graph,leg_h)
    legs=[leg_label==leg_label[i] for i in leg_seed]

    check(.28<hem<.55 and all(q.sum()>len(y)*.02 for q in legs+arms),'Incomplete limb sheets')
    # A short sagittal section finds the narrow neck and the forward step of the chin.
    grid=np.arange(arm_h+.08,.895,.002)
    central=p[np.abs(x)<.013]
    front=np.array([np.percentile(central[np.abs(central[:,1]-h)<.002,2],98) for h in grid])
    jump=front[4:]-front[:-4]
    jaw=float(grid[jump.argmax()+2])
    check(jump.max()>.012,'No chin transition in upper profile')
    neck=jaw-(jaw-arm_h)*.19
    levels=below(p,graph,jaw+.012)
    hair=(levels>=0)&(levels!=levels[leg_seed[0]])
    hair&=y>arm_h
    # Extrapolate hip position from the detached thighs and dress hem.
    hip=leg_h+(arm_h-leg_h)*.35
    heights=dict(arm_merge=arm_h,leg_cut=leg_h,skirt_hem=hem,jaw=jaw,neck=neck,hip=hip)
    pivots={}
    tracks=dict(hair=hair)
    report={'levels_ratio':heights,'sides':{},'free_hair_samples':int(hair.sum())}
    def torso(h):
        v=p[(np.abs(x)<.026)&(np.abs(y-h)<.007)]
        q=middle(v)
        q[0]=0.
        q[1]=h
        return q
    # Derive torso guides at the observed span from hips to the shirt collar.
    for name,t in [('Hips',0),('Spine',.27),('Chest',.53),('UpperChest',.77),('Neck',1)]:
        h=hip+(neck-hip)*t
        pivots[name]=torso(h)
    pivots['Head']=torso(jaw-.003)
    pivots['crown']=np.array([0.,.969,middle(p[y>.94])[2]])
    for i,(sign,s) in enumerate(SIDES):
        arm=p[arms[i]]
        leg=p[legs[i]]
        tracks['arm.'+s]=arms[i]
        tracks['leg.'+s]=legs[i]
        check(abs(arm[:,0].min() if sign>0 else arm[:,0].max())>.035,'Attached sleeve ambiguity')
        # Estimate wrist from the strongest cuff expansion in planes perpendicular to forearm.
        tips=float(arm[:,1].min())
        a=slab(arm,tips+(arm_h-tips)*.42)
        b=slab(arm,tips+(arm_h-tips)*.72)
        along=unit(b-a)
        u=(arm-a)@along
        lateral=unit(np.cross(along,[0.,0.,1.]))
        front_axis=unit(np.cross(lateral,along))
        wx=(arm-a)@lateral
        wz=(arm-a)@front_axis
        scan=np.linspace(u.min()*.66,u.min()*.11,38)
        section=[]
        for step in scan:
            r=(np.abs(u-step)<.004)
            section.append(np.diff(np.percentile(wx[r],[3,97]))[0]*np.diff(np.percentile(wz[r],[3,97]))[0])
        change=np.array(section[4:])-section[:-4]
        cutoff=scan[np.argmax(change)+2]
        hand_points=arm[u<cutoff]
        wrist=middle(arm[np.abs(u-cutoff)<.005])
        hand_tip=middle(arm[u<np.percentile(u,6)])
        # Find top of the jacket just outside the chest and below the hair.
        top_ref=slab(arm,arm_h-.011)
        outer=(sign*x>abs(top_ref[0])*.92)&(y>arm_h)&(y<jaw-.024)&(abs(z-top_ref[2])<.027)&(~hair)
        jacket_top=float(np.percentile(y[outer],99.5))
        sh_y=jacket_top-(jacket_top-arm_h)*.23
        width=np.percentile(sign*x[outer&(abs(y-sh_y)<.012)],98)
        arm_range=np.ptp(arm[abs(arm[:,1]-top_ref[1])<.006,0])
        shoulder=np.array([sign*(width-.47*arm_range),sh_y,top_ref[2]])
        elbow=slab(arm,sh_y+.53*(wrist[1]-sh_y))
        clavicle=pivots['UpperChest']*.74+shoulder*.26
        clavicle[1]=sh_y
        for n,v in zip(['shoulder','upper_arm','forearm','hand','palm'],[clavicle,shoulder,elbow,wrist,hand_tip]):
            pivots[n+'.'+s]=v
        # Sample the narrow ankle and the bend of the forward knee profile.
        ankle_grid=np.linspace(.045,.119,28)
        def area(h):
            r=leg[np.abs(leg[:,1]-h)<.004]
            return np.ptp(r[:,0])*np.ptp(r[:,2])
        ankle=slab(leg,ankle_grid[np.argmin([area(h) for h in ankle_grid])])
        foot=leg[leg[:,1]<ankle[1]]
        end=middle(foot[foot[:,2]>np.percentile(foot[:,2],96)])
        toe_z=ankle[2]+.62*(end[2]-ankle[2])
        toe=middle(foot[abs(foot[:,2]-toe_z)<.006])
        knee_y=ankle[1]+.5*(hip-ankle[1])
        knee=slab(leg,knee_y,.007)
        thigh=slab(leg,leg_h-.021,.008)
        thigh[1]=hip
        thigh[2]=(thigh[2]+pivots['Hips'][2])*.5
        for n,v in zip(['thigh','shin','foot','toe','tip'],[thigh,knee,ankle,toe,end]):
            pivots[n+'.'+s]=v
        report['sides'][s]=dict(arm_samples=len(arm),leg_samples=len(leg),hand_samples=len(hand_points),cuff_response=float(change.max()),
                fingertips_ratio=tips,jacket_top_ratio=jacket_top)
    return pivots,tracks,report


def chains():
    # parent, joint, guide. Direction is the bone's local +Y axis.
    yield 'Root','Hips','Spine'
    yield 'Hips','Spine','Chest'
    yield 'Spine','Chest','UpperChest'
    yield 'Chest','UpperChest','Neck'
    yield 'UpperChest','Neck','Head'
    yield 'Neck','Head','crown'
    for _,s in SIDES:
        for first,branch in [('UpperChest',['shoulder','upper_arm','forearm','hand','palm']),
                             ('Hips',['thigh','shin','foot','toe','tip'])]:
            branch=[b+'.'+s for b in branch]
            for a,b,c in zip([first]+branch,branch,branch[1:]):
                yield a,b,c

NAMES=['Root']+[j for _,j,_ in chains()]

def rig_graph(points):
    nodes=[dict(name='Armature',children=[1]),dict(name='Root')]
    world={'Root':np.eye(4)}
    for parent,name,target in chains():
        mat=np.eye(4)
        mat[:3,3]=points[name]
        y=unit(points[target]-points[name])
        hint=[0.,1.,0.] if abs(y[2])>.76 or name.startswith('shoulder.') else [0.,0.,1.]
        x=unit(np.cross(y,hint))
        mat[:3,:3]=np.column_stack([x,y,np.cross(x,y)])
        world[name]=mat
        local=np.linalg.inv(world[parent])@mat
        nodes[1+NAMES.index(parent)].setdefault('children',[]).append(len(nodes))
        nodes.append(dict(name=name,translation=local[:3,3].tolist(),rotation=Rotation.from_matrix(local[:3,:3]).as_quat().tolist()))
    nodes.append(dict(name='Character',mesh=0,skin=0))
    tree=dict(nodes=nodes,skins=[dict(name='Character FK',inverseBindMatrices=0,skeleton=1,joints=list(range(1,len(NAMES)+1)))],
              scenes=[dict(nodes=[0,len(nodes)-1])])
    ibm=np.stack([np.linalg.inv(world[n]).T.reshape(-1) for n in NAMES]).astype('f4')
    return tree,ibm

def weights(p,graph,points,tracks,levels):
    x,y,z=p.T
    hip,hem,legcut,armcut,jaw=[levels[k] for k in ['hip','skirt_hem','leg_cut','arm_merge','jaw']]
    hair=tracks['hair']
    leg=tracks['leg.L']|tracks['leg.R']
    hand_project={}
    collar=np.zeros(len(y),'f4')
    arm=np.zeros_like(collar)
    mat=np.zeros((len(y),len(NAMES)),'f4')
    def assign(name,x):
        mat[:,NAMES.index(name)]=x
    def transition(center,wide):
        return smooth(center-wide,center+wide,y)
    for sign,s in SIDES:
        suffix='.'+s
        side=sign*x>0
        shoulder,elbow,wrist,palm=[points[n+suffix] for n in ('upper_arm','forearm','hand','palm')]
        # Sleeve below armpit is a topological component. Above it, continue the
        # shoulder axis through the jacket volume, then relax on surface edges.
        direction=unit(shoulder-elbow)
        v=p-elbow
        radial=np.linalg.norm(v-np.outer(v@direction,direction),axis=1)
        cuff=tracks['arm'+suffix]
        radius=np.percentile(radial[cuff&(abs(y-armcut)<.008)],93)
        cap=(1-smooth(radius*.74,radius*1.60,radial))*side*(~hair)
        cap*=1-smooth(shoulder[1]+radius*.37,shoulder[1]+radius*1.35,y)
        t=smooth(armcut-radius*.90,armcut,y)
        extent=(1-t)*cuff+t*cap
        span=abs(shoulder[0])
        high=transition(armcut+.04,.034)*(1-transition(shoulder[1]+radius*.8,.037))
        elastic=high*smooth(.18*span,.84*span,sign*x)*(1-smooth(.84*span,span*1.4,sign*x))
        elastic*=1-smooth(.025,.065,abs(z-shoulder[2]))
        elastic*=~hair
        clav=np.maximum(elastic,extent)
        rotate=extent*smooth(.65*span,1.23*span,sign*x+.43*(shoulder[1]-y))
        arm+=rotate
        collar+=clav
        elbow_dist=(p-elbow)@unit(wrist-shoulder)
        fore=rotate*smooth(-radius*.90,radius*.90,elbow_dist)
        wrist_dist=(p-wrist)@unit(palm-elbow)
        hand=fore*smooth(-radius*.30,radius*.36,wrist_dist)
        hand_project[s]=wrist_dist
        assign('shoulder'+suffix,clav-rotate)
        assign('upper_arm'+suffix,rotate-fore)
        assign('forearm'+suffix,fore-hand)
        assign('hand'+suffix,hand)
    main=np.clip(1-collar,0,1)
    # Detached bangs are assigned to the head by connectivity, even where
    # they hang lower than the neck and overlap the jacket in projection.
    head=np.maximum(hair,transition(jaw-.014,.014))
    neck=np.maximum(head,transition(points['Neck'][1]-.004,.021))
    upper=np.maximum(neck,transition(points['UpperChest'][1],.034))
    chest=np.maximum(upper,transition(points['Chest'][1],.036))
    spine=np.maximum(chest,transition(points['Spine'][1],.038))
    assign('Head',main*head)
    assign('Neck',main*(neck-head))
    assign('UpperChest',main*(upper-neck))
    assign('Chest',main*(chest-upper))
    assign('Spine',main*(spine-chest))
    # Hem follows the thighs lightly. A side-continuous skirt blend avoids a
    # split in the material at x=0 and fades before the leg/cloth intersection.
    leg_weight=leg*(1-smooth(hem-.016,legcut,y))
    skirt_weight=(~leg)*main*(1-smooth(hem-.005,legcut+.012,y))*.57
    assign('Hips',main*(1-spine)-leg_weight-skirt_weight)
    for sign,s in SIDES:
        suffix='.'+s
        thigh,knee,ankle,toe=[points[n+suffix] for n in ('thigh','shin','foot','toe')]
        leg_this=leg_weight*tracks['leg'+suffix]
        knee_dist=(p-knee)@unit(ankle-thigh)
        shin=leg_this*smooth(-.036,.036,knee_dist)
        foot=shin*(1-transition(ankle[1],.024))
        toe_part=foot*smooth(toe[2]-.018,toe[2]+.018,z)
        blend_width=(points['thigh.L'][0]-points['thigh.R'][0])*.675
        blend=smooth(-blend_width,blend_width,sign*x)
        assign('thigh'+suffix,leg_this-shin+skirt_weight*blend)
        assign('shin'+suffix,shin-foot)
        assign('foot'+suffix,foot-toe_part)
        assign('toe'+suffix,toe_part)
    check(mat.min()>-.0001 and np.abs(mat.sum(1)-1.).max()<.0001,'Surface masks overlap')
    # Relax transition bands on actual mesh adjacency instead of spatial
    # nearest-neighbour propagation across folds. Preserve common UV splits.
    boundary=(np.abs(graph@mat-mat*np.diff(graph.indptr)[:,None])>.0001).any(1)
    for _ in range(4):boundary|=(graph@boundary.astype('f4')>0)
    ids=np.where(boundary)[0]
    a=graph[ids].tocsr()
    a.data*=.75/np.repeat(np.diff(a.indptr),np.diff(a.indptr))
    fixed=a@mat
    sub=a[:,ids].tocsr()
    patch=mat[ids].copy()
    fixed-=sub@patch
    for _ in range(22):
        patch=.25*patch+(sub@patch)+fixed
    mat[ids]=patch
    mat=np.maximum(mat,0.)
    # Use a continuous taper where a fifth competing influence would otherwise
    # force a discontinuous hard cutoff.
    order=np.argpartition(-mat,4,axis=1)[:,:5]
    top=order[:,:4]
    w=np.take_along_axis(mat,top,axis=1)
    extra=np.take_along_axis(mat,order[:,4:],axis=1)
    tapered=np.maximum(w-extra,0.)
    ok=tapered.sum(1)>.1
    w[ok]=tapered[ok]
    w[w<.00002]=0.
    w/=w.sum(1,keepdims=True)
    top[w==0]=0
    order=np.argsort(-w,axis=1)
    j=np.take_along_axis(top,order,axis=1).astype('u1')
    w=np.take_along_axis(w,order,axis=1)
    check(np.max(abs(w.sum(1)-1))<1.e-6,'Weight sum')
    check(np.all((j[:,0]>0)&np.isfinite(w[:,0])),'Missing weights')
    return j,w

def summarize(j,w):
    return {name:int(((j==i)&(w>0)).sum()) for i,name in enumerate(NAMES)}

def solve(src,out):
    m=Model(src)
    check(len(m.prims)==1 and not m.g.get('skins'),'Expected one unrigged primitive')
    p,k,A,h,o=geometry(m)
    piv,tracks,report=detect(p,A)
    print('Detected',report,flush=True)
    world={n:q*h+o for n,q in piv.items()}
    tree,ibm=rig_graph(world)
    j,w=weights(p,A,piv,tracks,report['levels_ratio'])
    count=summarize(j,w)
    check(all(count[n]>0 for n in NAMES[1:]),'Unweighted joint')
    report.update(source_sha256=m.hash,height_m=h,offset=o.tolist(),geometry_vertices=len(p),
        source_triangles=len(m.triangles(0)),joints=NAMES,joint_guides_m={n:q.tolist() for n,q in world.items()},
        sources='input geometry only, no other character or texture',weights_per_joint=count,
        influenced_by=np.bincount((w>0).sum(1)).tolist(),max_sum_error=float(abs(w.sum(1)-1.).max()),
        version=dict(numpy=np.__version__))
    out.mkdir(parents=True,exist_ok=True)
    np.savez(out/'skin.npz',keys=k,j=j,w=w,ibm=ibm)
    (out/'skeleton.json').write_text(json.dumps(tree,indent=2),encoding='utf8')
    (out/'fit.json').write_text(json.dumps(report,indent=2,allow_nan=False),encoding='utf8')
    print('PASS fitted joints',count,flush=True)

if __name__=='__main__':
    args=argparse.ArgumentParser(description=__doc__)
    args.add_argument('--input',type=Path,required=True)
    args.add_argument('--out',type=Path,required=True)
    opt=args.parse_args()
    solve(opt.input,opt.out)




