"""Single input, no benchmark dependencies. Python 3.13."""
import argparse,hashlib,sys,time,traceback,platform
from pathlib import Path
from project import Scene,dump
from probe import zoom
from isolate import isolate
from segment import segment,NAMES
from bake import bake
from iris import centers
from detector.detect import detect
import numpy as np

ROOT=Path(__file__).resolve().parent
def digest(path):
    with Path(path).open('rb') as src:return hashlib.file_digest(src,'sha256').hexdigest()
def run(source,out):
    started=time.perf_counter()
    stamps={}
    def stage(name):
        stamps[name]=round(time.perf_counter()-started,3)
        print(name,stamps[name],flush=True)
    inputs=digest(source)
    s=Scene(source);s.initial(out);stage('front')
    detected=detect(out/'front.png')
    dump(out/'detection.json',detected)
    if detected['score']<.60:raise ValueError('Weak face detection')
    f,face,front,d=zoom(s,detected,out)
    stage('landmarks')
    im,buf,occ,idx=isolate(s,f,d,front,out)
    labels,regions=segment(f,im,buf,d,occ,out);stage('partition')
    data=bake(s,f,front,buf,labels,im,occ,out,idx)
    iris=centers(im,labels,out)
    stage('atlas_and_replay')
    issues=[]
    if min(d['peak'][5:])<.45:issues.append('weak_landmark_support')
    if len(iris)<2:issues.append('review_iris_centers')
    for k in NAMES[2:7]:
        a=regions[k]
        if not a['pixels']:raise ValueError('Empty region '+k)
        if a['hidden_by_fringe']/a['pixels']>.2:issues.append(k+'_fringe_occlusion')
        if data['uv0_nearest'][k]['iou']<.9:issues.append(k+'_thin_on_uv0')
        if a.get('support',1)<.6:issues.append(k+'_weak_line')
    if min(regions[k]['pixels'] for k in ['brow_L','brow_R'])/max(regions[k]['pixels'] for k in ['brow_L','brow_R'])<.78:
        issues.append('brow_area_asymmetry')
    assert digest(source)==inputs
    parts=['run.py','project.py','probe.py','isolate.py','segment.py','bake.py','side.py','iris.py','detector/detect.py','detector/models/manifest.json']
    dump(out/'trace.json',dict(source=source.name,sha256=inputs,python=platform.python_version(),gpu=s.ctx.info['GL_RENDERER'],
        stages_end_seconds=stamps,source_files={n:digest(ROOT/n) for n in parts},outputs={n:digest(out/n) for n in ['detection.json','features.json','labels.png','coarse.png','visible.png','UV0/IDs.png','UV1/IDs.png','iris.json','Regions.glb']}))
    result=dict(status='review' if issues else 'ok',input_sha256=inputs,
        metrics=dict(box_score=round(detected['score'],6),landmarks=len(d['pixels']),face_triangles=data['face_triangles'],
          image_width=s.w,elapsed_seconds=stamps['atlas_and_replay'],
          frontal_uv0_iou={k:round(v['iou'],4) for k,v in data['uv0_nearest'].items()},
          side_extra_texels=data['side_supplement']['additional_uv0_texels']),
        review=issues,files=['Regions.glb','UV0/IDs.png','UV1/IDs.png','legend.json','features.json','segmentation.json','iris.json','projection.json','keypoints.png','inspection_0.png','inspection_-45.png','inspection_45.png','trace.json'])
    dump(out/'result.json',result)
    return result
if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('--input',type=Path,required=True)
    p.add_argument('--out',type=Path,required=True)
    args=p.parse_args()
    out=args.out.resolve()
    out.mkdir(parents=True,exist_ok=False)
    try:print(run(args.input.resolve(strict=True),out))
    except Exception as error:
        (out/'error.log').write_text(traceback.format_exc(),encoding='utf-8')
        dump(out/'result.json',{'status':'error','reason':str(error),'log':'error.log'})
        raise
