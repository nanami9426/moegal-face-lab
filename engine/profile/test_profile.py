"""Numerical probes for the depth pass and dihedral angle. No source assets used."""
from types import SimpleNamespace
import sys
sys.dont_write_bytecode=True
from profile_qa import depth,edge_groups,norm,mg,np

p=np.array([[-1.,-1.,0.],[0.,-1.,0.],[1.,-1.,-1.],
            [-1.,1.,0.],[0.,1.,0.],[1.,1.,-1.]])
t=np.array([[0,1,4],[0,4,3],[1,2,5],[1,5,4]])
m=SimpleNamespace(p=p,t=t,n=norm(p,t),code=np.array([1,1,2,2]))
ctx=mg.create_standalone_context(require=330)
n=512
z,tag=depth(ctx,m,np.zeros(3),1.,n)
x=(np.arange(n)+.5)*2/n-1
np.testing.assert_allclose(z+np.maximum(0.,x),0.,atol=1e-6)
assert (tag[:,:n//2]==1).all() and (tag[:,n//2:]==2).all()
a=edge_groups(m,np.zeros(3),2.,z)
assert abs(a['outer_join']['max']-45)<1e-4
assert a['outer_join']['count']==1
m.p[:,2]-=.125
z2,_=depth(ctx,m,np.zeros(3),1.,n)
np.testing.assert_allclose(z-z2,.125,atol=1e-6)
ctx.release()
print('OK: exact depth, ownership, 45-degree fold, 0.125 mm common recession')
