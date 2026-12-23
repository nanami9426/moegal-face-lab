"""Generate albedo, GLB, an MToon scene and views from facial regions. No training or network."""
import os,argparse,sys,time,json,subprocess,traceback,platform
from pathlib import Path
from sample import digest,read,write
from eye_layers import generate
from inspect_seam import evaluate
from verify import validate
from export.attach import attach
ROOT=Path(__file__).resolve().parent
BLENDER=Path(r'C:\Program Files\Blender Foundation\Blender 5.2\blender.exe')
BLENDER=Path(os.environ.get('BLENDER_EXE',BLENDER))
def execute(source,regions_dir,out):
    start=time.perf_counter()
    inputs=['face.png','occlusion.png','labels.png','features.json','iris.json','exposed.png','segmentation.json','frame.json','original_triangles.npz','trace.json']
    origin=read(regions_dir/'trace.json')
    assert digest(source)==origin['sha256'],'Partition and original GLB must be from the same run'
    hashes={name:digest(regions_dir/name) for name in inputs}
    for name,value in origin['outputs'].items():
        if name in hashes:assert hashes[name]==value,'Inconsistent partition '+name
    print('Sampling facial regions and fitting texture',flush=True)
    measures=generate(regions_dir,out)
    checks=validate(out)
    paint_time=time.perf_counter()-start
    meta=attach(source,regions_dir,out/'Face.png',out)
    build_time=time.perf_counter()-start
    print('Checking embedded UV1 and rendering MToon views',flush=True)
    def blender(stem,script,args):
        with (out/(stem+'.log')).open('wb') as log:
            command=[str(BLENDER),'-b','--factory-startup','--disable-autoexec','-noaudio','--python-exit-code','1','-t','8','-P',str(ROOT/script),'--',*map(str,args)]
            subprocess.run(command,check=True,stdout=log,stderr=subprocess.STDOUT)
    blender('verify','export/check_blender.py',[out])
    blender('render','render/render.py',[out/'Aoi.glb',regions_dir/'frame.json',out/'views','--blend'])
    native=read(out/'views/render.json')
    assert any(m['material']=='AutoFace' and m['texCoord']==1 and m['packed'] for m in native['materials'])
    assert all((out/'views'/(a+'.png')).is_file() for a in ['front','left','right','side','low_front','low_right','low_left'])
    assert any(m['material']=='AutoBody' and m['texCoord']==0 and m['packed'] for m in native['materials'])
    ridge=evaluate(regions_dir,out/'views')
    write(out/'neck_inspection.json',ridge)
    print('Creating a self-contained camera-follow material and comparison frames',flush=True)
    with (out/'gaze.log').open('wb') as log:
        subprocess.run([sys.executable,'-B',str(ROOT/'render/make_eyes.py'),str(out/'views/MToon.blend'),
                    str(out),str(out/'live'),'--blender',str(BLENDER),'--review'],check=True,stdout=log,stderr=subprocess.STDOUT)
    import cv2
    import numpy as np
    gaze={}
    for angle in ['front','left','right','low_right','side']:
        def rgb(name):
            a=cv2.imread(str(name))
            assert a is not None
            return a.astype('i2')
        ref=rgb(out/'views'/(angle+'.png'))
        off=rgb(out/'live/review'/(angle+'_off.png'))
        on=rgb(out/'live/review'/(angle+'_on.png'))
        diff=np.abs(off-on)
        gaze[angle]=dict(disabled_error=int(np.abs(ref-off).max()),changed_pixels=int((diff.max(2)>2).sum()))
    assert gaze['right']['changed_pixels']>0 and gaze['left']['changed_pixels']>0
    write(out/'gaze_inspection.json',gaze)
    files=['Face.png','Features.png','Skin.png','Face.svg','Features.svg','Aoi.glb','parameters.json','attach.json','uv1.npz','face_indices.npz']
    files+=['Base.png','ChangeMask.png','seam.json','excluded.npz','live/eyes.json']
    files+=['layers/'+f.name for f in sorted((out/'layers').iterdir()) if f.is_file()]
    scripts=['eye_layers.py','verify.py','inspect_seam.py','render/make_eyes.py','render/shader.py','export/seam.py','export/fringe.py','export/hairfix.py','sample.py','run.py','export/attach.py','export/extend.py','export/check_blender.py','render/render.py','render/plugin.txt']
    write(out/'freeze.json',dict(input_sha256=origin['sha256'],partition=hashes,python=platform.python_version(),
         source={a:digest(ROOT/a) for a in scripts},artifacts={a:digest(out/a) for a in files},
         views={a:digest(out/'views'/(a+'.png')) for a in native['views']}))
    review=['inspect_occluded_eyebrow_ends','check_oblique_inner_lids']
    if any(r['largest_component']>6 for r in ridge.values()):review.append('dark_neck_line')
    if any(r.get('needs_manual_review') for r in ridge.values()):review.append('low_neck_skin_support')
    if any(r['disabled_error']>1 for r in gaze.values()) or gaze['front']['changed_pixels']:review.append('gaze_neutral_mismatch')
    if meta['hair'].get('review'):review.append(meta['hair']['review'])
    if min(e['span'] for e in measures['brows'])<.7*max(e['span'] for e in measures['brows']):
        review.append('detected_brow_lengths_asymmetric')
    result=dict(status='review' if review else 'ok',review=review,
        metrics=dict(triangles=meta['triangles'],face_triangles=meta['face_triangles'],uv1_vertices=meta['face_vertices'],
          layers=checks['count'],removed_fringe_triangles=meta['hair'].get('total_excluded',0),
          low_view_red_ridge_pixels={a:r['red_ridge_pixels'] for a,r in ridge.items()},
          texture_size=2*native['frame']['size'],source_attributes_preserved=all(meta['readback'].values()),
          stages_seconds=dict(texture=round(paint_time,2),export=round(build_time-paint_time,2),total=round(time.perf_counter()-start,2))),
        files=['Aoi.glb','Face.png','Face.svg','Features.svg','layers/manifest.json','Base.png','seam.json',
               'views/MToon.blend','live/Eyes.blend','neck_inspection.json','gaze_inspection.json','freeze.json']+
               ['views/'+a+'.png' for a in native['views']])
    write(out/'result.json',result)
    return result
if __name__=='__main__':
    p=argparse.ArgumentParser()
    for field in ['input','partition','out']:p.add_argument('--'+field,type=Path,required=True)
    opt=p.parse_args();out=opt.out.resolve()
    out.mkdir(exist_ok=False,parents=True)
    try:print(execute(opt.input.resolve(),opt.partition.resolve(),out))
    except Exception as ex:
        (out/'error.log').write_text(traceback.format_exc(),encoding='utf8')
        write(out/'result.json',dict(status='error',reason=str(ex),log='error.log'))
        raise
