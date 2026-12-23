"""Validate the two exact UE Custom nodes together on D3D11 at measured UV coordinates."""
import argparse
import hashlib
import json
from pathlib import Path
import sys

sys.dont_write_bytecode = True
from PIL import Image, ImageDraw, ImageFont
import numpy as np

from d3d import Device
from drive import sha, TARGETS

def load(path):
    return json.loads(path.read_bytes())

POSES = {
    'Neutral': {},
    'Half': dict(blink=(.5,.5)),
    'Closed': dict(blink=(1,1)),
    'Wink R': dict(blink=(1,0)),
    'Wink L': dict(blink=(0,1)),
    'Look L': dict(gaze=(-1,.3)),
    'Look R': dict(gaze=(1,-.3)),
    'Brow R': dict(brow=(1,0)),
    'Brow L': dict(brow=(0,1)),
    'Happy': dict(blink=(1,1),brow=(.3,.3),happy=1,smile=1),
    'Angry': dict(blink=(.19,.19),brow=(-.4,-.4),tilt=1,smile=-.8),
    'Sad': dict(blink=(.23,.23),brow=(.3,.3),tilt=-1,smile=-1),
    'Tilt': dict(tilt=1),
    'Jaw': dict(jaw=1),
    'Smile': dict(smile=1),
    'Smile eye': dict(happy=1),
}
for i, letter in enumerate('AIUEO'):
    POSES[letter] = dict(vowels=[int(j==i) for j in range(5)])


def iris_metrics(regions_dir, texture_dir, p, rendered):
    labels = np.asarray(Image.open(regions_dir/'labels.png'))
    source = np.asarray(Image.open(regions_dir/'exposed.png').convert('RGB'))
    shape = source.shape[:2][::-1]
    neutral = np.asarray(rendered.resize(shape,Image.Resampling.BOX))
    result = {}
    for i,side in enumerate('RL'):
        eye = p['eyes'][i]
        opening = np.asarray(Image.open(texture_dir/'layers'/(side+'_mask.png')).getchannel('A').resize(
            shape,Image.Resampling.BOX)) > 127
        ref = labels==2+i
        visible = opening & ref
        y,x = np.nonzero(visible)
        u = (x-eye['center'][0])/eye['rad']
        v = (y-eye['center'][1])/eye['rad']
        row = dict(aperture_iou=float(visible.sum()/(opening|ref).sum()),
                   measured_lower_band=eye['bands'][-1])
        groups = dict(lower=(np.abs(u)<.35)&(v>.54)&(v<.8),
                      mid=(np.abs(u)>.38)&(np.abs(u)<.63)&(v>.1)&(v<.36),
                      upper=(u>.28)&(u<.58)&(v<-.22)&(v>-.53))
        for name,selected in groups.items():
            if np.any(selected):
                row[name]=dict(source_rgb=np.median(source[y[selected],x[selected]],axis=0).tolist(),
                               shader_rgb=np.median(neutral[y[selected],x[selected]],axis=0).tolist(),
                               pixel_count=int(selected.sum()))
        if eye['glints']:
            glint=eye['glints'][0]
            gx,gy=glint['pos']
            core=np.hypot(x-gx,y-gy)<glint['r']*.5
            if np.any(core):
                row['primary_glint']=dict(source_rgb=np.median(source[y[core],x[core]],axis=0).tolist(),
                                          shader_rgb=np.median(neutral[y[core],x[core]],axis=0).tolist())
        result[side]=row
    return result


def sheet(renders, out):
    layout = [('Neutral','Look L','Look R'), ('Half','Wink R','Closed'),
              ('Happy','Angry','Sad'), ('A','I','U'), ('E','O','Smile')]
    width = 510
    height = round(width * renders['Neutral'].height / renders['Neutral'].width)
    gap = 8
    panel = Image.new('RGB', ((width+gap)*3+gap, (height+gap+35)*len(layout)+gap), '#19212b')
    pen = ImageDraw.Draw(panel)
    try:
        font = ImageFont.truetype('segoeui.ttf', size=19)
    except OSError:
        font = ImageFont.load_default(size=19)
    for r,names in enumerate(layout):
        for j,name in enumerate(names):
            x,y=gap+j*(width+gap), gap+r*(height+gap+35)
            pen.text((x+4,y), name, fill='#eef5ff', font=font)
            panel.paste(renders[name].resize((width,height), Image.Resampling.LANCZOS), (x,y+30))
    panel.save(out)


def verify(texture_dir,run,regions_dir=None):
    build=load(run/'build.json')
    folder=run/'ueinputs'
    if {k:sha(folder/k) for k in TARGETS} != build['sha256']:
        raise ValueError('UE input files have changed since build')
    if any(sha(texture_dir/key)!=digest for key,digest in build['source_sha256'].items()):
        raise ValueError('Texture input files have changed since build')
    meta=load(folder/'eyes.json')
    p=load(texture_dir/'parameters.json')
    w,h=meta['canvas_px']
    scale=w/meta['viewBox'][2]
    # Frame only the current actor's sampled eyes, brows and mouth. No previous model coordinates.
    roots=np.array(list(meta['crops'].values()))
    ext=max(e['height'] for e in p['eyes'])*scale
    x0,y0=np.maximum(0, np.floor(roots[:,:2].min(axis=0)-[.28*ext,.42*ext]).astype(int))
    x1=min(w,int((roots[:,0]+roots[:,2]).max()+.28*ext))
    m=p['mouth']
    y1=min(h,int((m['poly'][2]+.5+.7*m['span'])*scale))
    roi=tuple(map(int,(x0,y0,x1-x0,y1-y0)))
    split=round((np.mean([e['center'][0] for e in p['eyes']])+.5)*scale)-x0
    lips=round((m['poly'][2]+.5-.33*m['span'])*scale)-y0
    dev=Device(folder)
    report=dict(driver=dev.driver,feature_level=dev.level,profile='ps_5_0',engine_launched=False,
                output_sha256=build['sha256'],roi_xywh=roi,poses=POSES,changed_pixels={})
    renders={}
    try:
        dev.target(*roi[2:])
        neutral=dev.render(roi)
        reference=np.asarray(neutral)
        base=Image.open(texture_dir/'Face.png').convert('RGB').crop((x0,y0,x1,y1))
        diff=np.abs(np.asarray(base).astype(np.int16)-reference)
        report['neutral_vs_texture_roi_rgb']=dict(mae=float(diff.mean()),p99=float(np.percentile(diff,99)),
                                            max=int(diff.max()),pixels_over_8=int((diff.max(2)>8).sum()))
        for name,values in POSES.items():
            image=dev.render(roi, **values)
            changed=(np.asarray(image)!=reference).any(axis=2)
            report['changed_pixels'][name]=int(changed.sum())
            if name!='Neutral' and not np.any(changed):
                raise ValueError('No response: '+name)
            if name in ('Brow R','Wink R') and changed[:,split:].any():
                raise ValueError('Right controls affect left eye')
            if name in ('Brow L','Wink L') and changed[:,:split].any():
                raise ValueError('Left controls affect right eye')
            if name in ('A','I','U','E','O','Jaw','Smile') and changed[:lips,:].any():
                raise ValueError('Mouth affects eyes')
            if name in ('Look L','Look R','Half','Closed','Wink R','Wink L','Brow R','Brow L','Tilt','Smile eye') and changed[lips:,:].any():
                raise ValueError('Eye controls affect mouth')
            renders[name]=image
        variants={hashlib.sha256(renders[k].tobytes()).digest() for k in 'AIUEO'}
        if len(variants)!=5:
            raise ValueError('Identical vowels')
        test=dev.render(roi,blink=(1,1),gaze=(1,-1))
        if test.tobytes()!=renders['Closed'].tobytes():
            raise ValueError('Gaze leaks through completely closed lids')
        report['checks']=dict(independent_eye_and_brow_sides=True,isolated_eyes_and_mouth=True,
            closed_gaze_identical=True,distinct_vowels=len(variants))
        sheet(renders,run/'sheet.png')
        if regions_dir is not None:
            if (regions_dir/'trace.json').is_file() and build.get('input_glb_sha256') and load(regions_dir/'trace.json')['sha256']!=build['input_glb_sha256']:
                raise ValueError('Partition and texture sources differ')
            dev.target(w,h)
            report['iris']=iris_metrics(regions_dir,texture_dir,p,dev.render((0,0,w,h)))
    finally:
        dev.close()
    (run/'validation.json').write_text(json.dumps(report,indent=2,allow_nan=False)+'\n',encoding='utf8')
    print(json.dumps({k:report[k] for k in ('driver','checks','neutral_vs_texture_roi_rgb')}))
    return report


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--texture',dest='texture_dir',type=Path,required=True)
    parser.add_argument('--run',type=Path,required=True)
    parser.add_argument('--partition',dest='regions_dir',type=Path)
    verify(**vars(parser.parse_args()))
