"""Check sparse layer export, alpha mask clipping and source-over composition."""
from pathlib import Path
from time import perf_counter
import sys
import cv2,numpy as np
import eye_layers as el

def load(src):
    a=cv2.imdecode(np.frombuffer(src,"u1"),cv2.IMREAD_UNCHANGED)
    assert a.shape[2]==4
    return a

def box(plane): return cv2.boundingRect(plane[:,:,3])
def premul(plane):
    p=np.array(plane,dtype='f4')
    p[:,:,:3]*=p[:,:,3:]/255.
    return p

def validate(folder,full=False):
    start=perf_counter()
    data=el.read(folder/'parameters.json')
    folder_layers=folder/'layers'
    manifest=el.read(folder_layers/'manifest.json')
    n=manifest['canvas_px'][0]
    eyes=manifest['eyes']
    defs,ink,layers,_=el.build_layers(data,manifest['gaze'],[eyes[k]['blink'] for k in 'RL'])
    svg=(folder/'Features.svg').read_text(encoding='utf8')
    assert svg.endswith(defs+ink+'</svg>'), 'parameters do not reproduce SVG'
    header=svg.split('<defs>')[0]
    result=load((folder/'Features.png').read_bytes())
    canvas=np.zeros((n,n,4),'f4')
    clipping={eye['clip'][0]:eye for eye in eyes.values()}
    clipped={name for m in eyes.values() for name in m['clip'][1:]}
    report=dict(count=len(layers),bbox_mismatch=[],sparse_max=0,sparse_mean_sum=0.)
    tiles={}
    for name,body in layers.items():
        layer=load((folder_layers/manifest['files'][name]).read_bytes())
        assert layer.shape==result.shape
        x,y,w,h=box(layer)
        tiles[name]=(x,y,w,h,premul(layer[y:y+h,x:x+w]))
        if not full:continue
        original=load(el.raster(header+defs+body+'</svg>'))
        if box(original)!=(x,y,w,h):report['bbox_mismatch'].append(name)
        original=original[y:y+h,x:x+w]
        if w*h:
            diff=np.abs(premul(original)-tiles[name][-1])
            report['sparse_max']=max(report['sparse_max'],float(diff.max()))
            report['sparse_mean_sum']+=float(diff.mean())
    def composite(dst,src):
        dst*=1-src[:,:,3:]/255.
        dst+=src
    def paint(dst,layer):
        x,y,w,h,v=tiles[layer]
        composite(dst[y:y+h,x:x+w],v)
    report['iris_hidden']={}
    for name in manifest['order']:
        if name in clipping:
            spec=clipping[name]
            xywh=[tiles[k][:4] for k in spec['clip']]
            x0,y0=np.min([v[:2] for v in xywh],axis=0)
            x1,y1=np.max([[x+w,y+h] for x,y,w,h in xywh],axis=0)
            area=np.zeros((y1-y0,x1-x0,4),'f4')
            for k in spec['clip']:
                x,y,w,h,v=tiles[k]
                composite(area[y-y0:y-y0+h,x-x0:x-x0+w],v)
            before=float(area[:,:,3].sum())
            x,y,w,h,mask=tiles[spec['mask']]
            sl=(slice(max(y,y0),min(y+h,y1)),slice(max(x,x0),min(x+w,x1)))
            temp=area[sl[0].start-y0:sl[0].stop-y0,sl[1].start-x0:sl[1].stop-x0]
            after=0
            if temp.size:
                temp*=mask[sl[0].start-y:sl[0].stop-y,sl[1].start-x:sl[1].stop-x,3:]/255.
                after=float(temp[:,:,3].sum())
                composite(canvas[sl],temp)
            report['iris_hidden'][name]=1-after/before
            if spec['blink']>=1: assert after==0
        elif name not in clipped:
            paint(canvas,name)
    diff=np.abs(premul(result)-canvas)
    support=(canvas[:,:,3]>0)|(result[:,:,3]>0)
    report.update(sparse_mean=report.pop('sparse_mean_sum')/len(layers),
        premul_max=float(diff.max()),premul_mean_on_ink=float(diff[support].mean()),seconds=perf_counter()-start)
    assert not report['bbox_mismatch'],report
    assert report['premul_mean_on_ink']<.5 and report['premul_max']<12,report
    el.write(folder/'checks.json',report)
    return report

if __name__=='__main__':
    print(validate(Path(sys.argv[1]),full='--full' in sys.argv))
