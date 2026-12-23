"""Run FaceLab on an upright character GLB. Optional --front guides eyelids. --chin enables local jaw rounding."""
import argparse, sys, subprocess, os, hashlib, time, json
from pathlib import Path
from preflight import prepare
from frame import setup
ROOT=Path(__file__).resolve().parent
def sha(path):
    with path.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--input',required=True,type=Path)
    ap.add_argument('--front',type=Path,help='Optional single frontal drawing for the lid curves')
    ap.add_argument('--out',required=True,type=Path)
    ap.add_argument('--stage',choices=['partition','texture','glb','fbx','ue'],default='glb')
    ap.add_argument('--driver',choices=['material','morph'],default='material',help='Facial animation driver for glb, fbx and ue stages')
    ap.add_argument('--strength',type=float,default=1.)
    ap.add_argument('--chin',type=float,default=0.,help='Optional chin strength 0..1, default off. Applies to glb/fbx/ue.')
    ap.add_argument('--qa',action='store_true')
    ap.add_argument('--reference',action='store_true',help='Skip eye normal correction for a control render')
    ap.add_argument('--engine',type=Path,default=Path(os.getenv('UE_ROOT','D:/UE_5.8')))
    ap.add_argument('--blender',type=Path,default=Path(os.getenv('BLENDER_EXE','C:/Program Files/Blender Foundation/Blender 5.2/blender.exe')))
    a=ap.parse_args()
    src=a.input.resolve(strict=True)
    out=a.out.resolve()
    if out.exists() or src.suffix.lower()!='.glb':ap.error('Provide a GLB and a new output directory')
    if a.stage!='ue' and a.qa:ap.error('--qa requires --stage ue')
    if not 0<=a.chin<=1:ap.error('--chin must be in [0,1]')
    if a.chin and a.stage in ('partition','texture'):ap.error('--chin requires glb, fbx or ue')
    if not 0<a.strength<=1:ap.error('strength must be in (0,1]')
    if a.stage!='partition' and not a.blender.is_file():ap.error('Blender not found')
    if a.stage=='ue' and not (a.engine/'Engine/Binaries/Win64/UnrealEditor-Cmd.exe').is_file():ap.error('UnrealEditor-Cmd not found')
    out.mkdir(parents=True)
    log=out/'logs';log.mkdir()
    env=dict(os.environ,BLENDER_EXE=str(a.blender.resolve()),PYTHONDONTWRITEBYTECODE='1',PYTHONUTF8='1')
    status=dict(input=src.name,input_sha256=sha(src),target=a.stage,driver=a.driver,reference=a.reference,steps=[],review=[],state='running')
    env.pop('FACE_DRAWING',None)
    if a.front:
        env['FACE_DRAWING']=str(a.front.resolve(strict=True))
        status['front_sha256']=sha(a.front)
    def read(name):return json.loads((out/name).read_text(encoding='utf8'))
    def save(): (out/'summary.json').write_text(json.dumps(status,indent=2,ensure_ascii=False),encoding='utf8')
    def run(name,code,*argv):
        print('Running',name,flush=True)
        start=time.monotonic()
        with (log/(name+'.log')).open('wb') as f:
            proc=subprocess.run([sys.executable,'-B','-X','utf8',str(ROOT/code),*map(str,argv)],env=env,stdout=f,stderr=subprocess.STDOUT,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        status['steps'].append(dict(name=name,seconds=round(time.monotonic()-start,3),code=proc.returncode))
        save()
        if proc.returncode:raise RuntimeError('Stage failed, see '+str(log/(name+'.log')))
    try:
        ready=out/'ready';part=out/'partition';tex=out/'texture';rig=out/'rig';drive=out/'drive';maps=drive/'ueinputs'
        prepare(src,ready)
        status['repaired_normals']=len(read('ready/preflight.json')['repairs'])
        run('partition','partition/run.py','--input',ready/'Source.glb','--out',part)
        status['review']+=read('partition/result.json')['review']
        if a.stage!='partition':
            run('texture','texture/run.py','--input',ready/'Source.glb','--partition',part,'--out',tex)
            status['review']+=read('texture/result.json')['review']
        if a.stage not in ('texture','partition'):
            run('rig','rig/rig.py','--input',src,'--texture',tex/'Aoi.glb','--out',rig)
            run('drive','drive/drive.py','--texture',tex,'--out',drive)
            setup(part,ready,maps)
            model=rig/'Aoi.glb'
            status['chin_strength']=a.chin
            if a.chin:
                run('chin','chin.py','--input',model,'--out',out/'chin','--strength',a.chin)
                status['chin']=read('chin/chin.json')
                run('chin_qa','chin_check.py','--before',model,'--after',out/'chin/Aoi.glb','--out',out/'chin/qa.json')
                model=out/'chin/Aoi.glb'
            args=['--input',model,'--maps',maps,'--out',out/'export','--stage',a.stage,'--driver',a.driver,'--strength',a.strength,'--blender',a.blender.resolve(),'--engine',a.engine.resolve()]
            if a.driver=='morph':args+=['--texture',tex]
            if a.qa:args+=['--qa']
            if a.reference:args+=['--reference']
            run('export','ue/pipeline.py',*args)
            status['glb_sha256']=sha(out/'export/game/Aoi.glb')
            if a.driver=='morph':
                export=read('export/run.json')
                if export['driver']!='morph' or status['glb_sha256']!=export['glb_sha256']:
                    raise RuntimeError('Morph export verification failed')
                for key in ('neutral_sha256','shape_count','shape_names','runtime_channels','fbx_shape_count','ue_shape_count','runtime_verified','runtime_bindings'):
                    if key in export:status[key]=export[key]
        if sha(src)!=status['input_sha256']:raise ValueError('Original file changed')
        status['state']='review' if status['review'] else 'ok'
    except Exception as e:
        status.update(state='failed',message=str(e))
        raise
    finally:save()
    print(out/'summary.json',status['state'])
if __name__=='__main__':main()
