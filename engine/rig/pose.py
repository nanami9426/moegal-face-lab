"""Inspect glTF's own position+skin streams under a deliberately small combined pose."""
from pathlib import Path
import sys,json
import numpy as np
sys.dont_write_bytecode=True
sys.path.insert(0,str(Path(__file__).resolve().parent))
from fit import Model,check,key,Rotation
from audit import renderer,cv2,mg

TEST={'Head':[0,13,-3],'upper_arm.L':[-5,0,16],'forearm.L':[-30,0,0],'hand.L':[0,0,10],
      'upper_arm.R':[0,0,-10],'forearm.R':[-9,0,0],'thigh.L':[-7,0,0],'shin.L':[13,0,0]}

class Posed(Model):
    def __init__(self,path,pose):
        super().__init__(path)
        self.override={}
        skin=self.g['skins'][0]
        # Matrices stored column-major. Compose the hierarchy, including any
        # parent transforms, then apply test angles in neutral model axes.
        inv=self.attr(skin['inverseBindMatrices']).astype(float).reshape(-1,4,4).transpose(0,2,1)
        world={}
        posed={}
        def node(index,parent,pparent):
            o=self.g['nodes'][index]
            transform=np.eye(4)
            transform[:3,:3]=Rotation.from_quat(o.get('rotation',[0.,0.,0.,1.])).as_matrix()
            transform[:3,3]=o.get('translation',[0.,0.,0.])
            w=parent@transform
            q=pparent@transform
            if o['name'] in pose:
                delta=Rotation.from_euler('xyz',pose[o['name']],degrees=True).as_matrix()
                q[:3,:3]=q[:3,:3]@w[:3,:3].T@delta@w[:3,:3]
            world[index]=w
            posed[index]=q
            for kid in o.get('children',[]):node(kid,w,q)
        for i in self.g['scenes'][0]['nodes']:node(i,np.eye(4),np.eye(4))
        base=np.stack([world[i] for i in skin['joints']])
        deformed=np.stack([posed[i] for i in skin['joints']])
        self.rest_error=float(np.abs(base@inv-np.eye(4)).max())
        check(self.rest_error<1e-6,'Inverse bind mismatch')
        matrices=deformed@inv
        self.stats=[]
        for i in (0,1):
            v=self.vertices(i,'POSITION').astype(float)
            j=self.vertices(i,'JOINTS_0')
            w=self.vertices(i,'WEIGHTS_0')
            a=np.sum(matrices[j]*w[...,None,None],axis=1)
            moved=np.einsum('nij,nj->ni',a[:,:3,:3],v)+a[:,:3,3]
            check(np.isfinite(moved).all(),'Non-finite skinned point')
            self.override[i]=moved.astype('f4')
            t=self.triangles(i)
            u=t.ravel()
            b=np.roll(t,-1,axis=1).ravel()
            length=np.linalg.norm(v[u]-v[b],axis=1)
            posed_length=np.linalg.norm(moved[u]-moved[b],axis=1)
            ratio=posed_length/length
            relative=np.abs(ratio-1.)
            diff=np.abs(length-posed_length)
            self.stats.append(dict(triangles=len(t),movement_max_m=float(np.linalg.norm(v-moved,axis=1).max()),
              abs_edge_strain_quantiles=np.quantile(relative,[.5,.95,.99,.999,1]).tolist(),edges_over_25pct=int(np.sum(relative>.25)),
              edge_delta_max_mm=float(diff.max()*1000),min_edge_m=float(length.min())))
    def vertices(self,primitive,semantic):
        if semantic=='POSITION' and primitive in self.override:
            return self.override[primitive]
        return super().vertices(primitive,semantic)

def main(path):
    base=Model(path)
    pose=Posed(path,TEST)
    p=np.vstack([base.vertices(i,'POSITION') for i in (0,1)])
    posed=np.vstack([pose.vertices(i,'POSITION') for i in (0,1)])
    k,reps,inv=np.unique(key(p),return_index=True,return_inverse=True)
    check(np.array_equal(posed,posed[reps][inv.ravel()]),'Skin split across seam')
    check(pose.stats[1]['edge_delta_max_mm']<.001,'Non-rigid face')
    report=dict(glb_sha256=base.hash,angles_xyz_deg=TEST,rest_matrix_max_error=pose.rest_error,
                edge_strain_percentiles=[50,95,99,99.9,100],seam_split_count=0,body=pose.stats[0],face=pose.stats[1])
    (path.parent/'pose.json').write_text(json.dumps(report,indent=2),encoding='utf8')
    ctx=mg.create_standalone_context(require=330)
    c=(p.min(0)+p.max(0))*.5
    span=np.ptp(p[:,1])*1.08
    neutral=renderer(ctx,base)
    skin=renderer(ctx,pose)
    preview=np.hstack([fn(672,1024,span,c,angle)[:,:,:3] for fn,angle in [(neutral,0),(skin,0),(skin,-65)]])
    check(cv2.imwrite(str(path.parent/'pose.png'),preview),'Render failed')
    print(report)
if __name__=='__main__':
    main(Path(sys.argv[1]).resolve())
