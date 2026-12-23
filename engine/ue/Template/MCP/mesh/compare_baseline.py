"""Optional. Compare FBXs produced by the same Blender version and export settings."""
from pathlib import Path
import sys, json, hashlib, array
import numpy as np
sys.dont_write_bytecode=True
sys.path.insert(0,str(Path(__file__).resolve().parent))
from audit_fbx import parse_fbx, fbx_stream, Model, guard, require, sha

def digests(path):
    doc,version=parse_fbx.parse(str(path))
    objects=next(el for el in doc.elems if el.id==b'Objects').elems
    def digest(nodes):
        h=hashlib.sha256()
        def add(e,root=False):
            if e.id in (b'LayerElementNormal',b'Smoothing'):
                return
            h.update(e.id)
            h.update(bytes(e.props_type))
            for prop in e.props[1 if root else 0:]:  # FBX object IDs are export-local
                body=prop.tobytes() if isinstance(prop,array.array) else repr(prop).encode('utf8')
                h.update(len(body).to_bytes(8,'little'))
                h.update(body)
            for ch in e.elems:
                add(ch)
        for e in sorted(nodes,key=lambda e:repr(e.props[1:])):
            add(e,True)
        return h.hexdigest()
    shape=next(o for o in objects if o.id==b'Geometry')
    smoothing=next(e for e in shape.elems if e.id==b'LayerElementSmoothing')
    require(next(e for e in smoothing.elems if e.id==b'MappingInformationType').props[0]==b'ByPolygon','Expected polygon smoothing')
    groups=np.asarray(next(e for e in smoothing.elems if e.id==b'Smoothing').props[0])
    return groups, {k.decode():digest([o for o in objects if o.id==k])
            for k in [b'Geometry',b'Deformer',b'Model',b'NodeAttribute',b'Material']}

def compare(baseline,candidate,base,path):
    original,revised=Model(baseline),Model(candidate)
    changed=(original.vertices(1,'NORMAL')!=revised.vertices(1,'NORMAL')).any(1)[original.triangles(1).ravel()]
    locked=(guard(original)[0]==0)[original.triangles(1).ravel()]
    smooth1,before=digests(base)
    smooth2,after=digests(path)
    smooth=smooth1!=smooth2
    face_triangles=changed.reshape(-1,3).any(1)
    outside_smoothing=smooth.copy()
    outside_smoothing[-len(face_triangles):]&=~face_triangles
    pos1,n1=fbx_stream(base)
    pos2,n2=fbx_stream(path)
    require(np.array_equal(pos1,pos2),'Geometry change')
    modified=(n1!=n2).any(1)
    face=modified[-len(changed):]
    body=modified[:-len(changed)]
    report=dict(fbx_baseline_sha256=sha(base.read_bytes()),fbx_candidate_sha256=sha(path.read_bytes()),
                fields_excluding_normals_and_smoothing_identical={k:v==after[k] for k,v in before.items()},
                geometry_sha256_excluding_normals_and_smoothing=before['Geometry'],positions_equal=True,
                smoothing_group_changes=int(smooth.sum()),smoothing_outside=int(outside_smoothing.sum()),body_corners=len(body),body_changes=int(body.sum()),face_changes=int(face.sum()),
                outside_changes=int(face[~changed].sum()),boundary_changes=int(face[locked].sum()),
                unchanged_due_to_encoding=int((changed&~face).sum()))
    print(report,flush=True)
    require(all(report['fields_excluding_normals_and_smoothing_identical'].values()),'Unexpected non-normal changes')
    require(not outside_smoothing.any() and not body.any() and not face[~changed].any() and not face[locked].any(),'Unaffected area changed')
    (path.parent/'baseline.json').write_text(json.dumps(report,indent=2),encoding='utf8')

if __name__=='__main__':
    import argparse
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--baseline',nargs=2,type=Path,metavar=('GLB','FBX'))
    parser.add_argument('--candidate',nargs=2,type=Path,metavar=('GLB','FBX'))
    parser.add_argument('files',nargs='*',type=Path,help='Alternatively supply both GLBs followed by both FBXs')
    args=parser.parse_args(sys.argv[sys.argv.index('--')+1:])
    if args.baseline or args.candidate:
        if args.files or not (args.baseline and args.candidate):
            parser.error('Supply --baseline and --candidate without positional files')
        args.files=[item for pair in zip(args.baseline,args.candidate) for item in pair]
    if len(args.files)!=4:parser.error('Expected two GLB and FBX pairs')
    compare(*(item.resolve() for item in args.files))



