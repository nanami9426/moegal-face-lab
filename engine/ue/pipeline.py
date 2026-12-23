"""Build a material- or morph-driven asset from a neutral skinned GLB. Windows, UE 5.8, Blender 5.2."""
import argparse, hashlib, json, os, re, shutil, subprocess, sys
from pathlib import Path

here=Path(__file__).resolve().parent
DRIVEN={'Joy','Angry','Sad','Surprise','Blink_R','Blink_L',
        'Viseme_A','Viseme_I','Viseme_U','Viseme_E','Viseme_O',
        'LookLeft','LookRight','LookUp','LookDown'}
EXTRA={m+t for m in ('Joy','Angry','Sad','Surprise') for t in ('Brow','Lid_R','Lid_L','Mouth')}|{'BlinkMid_R','BlinkMid_L'}
MANUAL={'HappyEyes','TongueUp','JawOpen','IrisSmall','IrisLarge'}
def sha(path):
    with path.open('rb') as f: return hashlib.file_digest(f,'sha256').hexdigest()

def read(path):
    return json.loads(path.read_text(encoding='utf-8-sig'))

def verify_import(report,keys):
    """Check every authored target, allowing FBX node prefixes and suffixes."""
    names=report.get('names') or []
    if report.get('count')!=len(keys) or len(names)!=len(keys) or len(set(names))!=len(keys):
        raise RuntimeError(f"Expected {len(keys)} UE morphs, got {report.get('count')}. Check logs/morphs.json")
    if sorted(report.get('slots',[]))!=['AutoBody','AutoFace']:
        raise RuntimeError('Expected AutoBody and AutoFace in logs/morphs.json')
    for key in keys:
        # The runtime prefers exact matches before looking for delimited names.
        exact=[name for name in names if name.casefold()==key.casefold()]
        matches=exact or [name for name in names if re.search(r'(?<![a-z0-9])'+re.escape(key)+r'(?![a-z0-9])',name,re.I)]
        if len(matches)!=1:
            raise RuntimeError(f'Unresolved UE morph {key}. Check logs/morphs.json')

def verify_runtime(text,total):
    bindings=re.findall(r'AOI_MORPH enabled=(\d+) matched=(\d+) total=(\d+)\b',text)
    if not bindings or any(tuple(map(int,m))!=(1,len(DRIVEN),total) for m in bindings):
        raise RuntimeError(f'Expected AOI_MORPH enabled=1 matched={len(DRIVEN)} total={total}. Check logs/preview.log')
    return len(bindings)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--out',type=Path,required=True,help='New output folder, never overwritten')
    p.add_argument('--input',type=Path,required=True,help='Neutral skinned mesh with AutoFace on UV1')
    p.add_argument('--maps',type=Path,required=True,help='Matching atlas, eye metadata and HLSL folder')
    p.add_argument('--driver',choices=['material','morph'],default='material')
    p.add_argument('--texture',type=Path,help='Matching texture directory with layers for morph builds. Default: sibling of drive')
    p.add_argument('--engine',type=Path,default=Path(os.getenv('UE_ROOT','D:/UE_5.8')))
    p.add_argument('--blender',type=Path,default=Path('C:/Program Files/Blender Foundation/Blender 5.2/blender.exe'))
    p.add_argument('--strength',type=float,default=1.)
    p.add_argument('--stage',choices=['normals','glb','fbx','ue'],default='ue')
    p.add_argument('--reference',action='store_true',help='Skip eye normal correction before applying the selected driver')
    p.add_argument('--qa',action='store_true',help='Run the resulting UE project and check all 52 captures')
    p.add_argument('--after',choices=['normals','glb','fbx'],help='Resume the verified output of this stage')
    args=p.parse_args()
    order = ['normals','glb','fbx','ue']
    if args.after and order.index(args.after) + 1 != order.index(args.stage):
        p.error('Only the next stage may use --after')
    src=args.input.resolve()
    maps=args.maps.resolve()
    morph=args.driver=='morph'
    texture=(args.texture or maps.parent.parent/'texture').resolve()
    out=args.out.resolve()
    exe=args.engine.resolve()/'Engine/Binaries/Win64/UnrealEditor-Cmd.exe'
    blender=args.blender.resolve()
    if not 0<args.strength<=1:p.error('strength must be in (0,1]')
    if args.qa and args.stage!='ue':p.error('--qa needs --stage ue')
    inputs=['eyes.json']
    if args.stage=='ue':
        inputs+=['portrait.ini','T_Body.png']
        if not morph:inputs+=['T_Eyes.png','T_Skin.png','eyes.hlsl','mouth.hlsl']
    required=[src]+[maps/x for x in inputs]
    if morph:
        required+=[texture/x for x in ['Face.png','Skin.png','layers/manifest.json','parameters.json']]
        required.append(here.parent/'shapes.py')
        if args.stage in ('fbx','ue'):required.append(here/'convert.py')
    if args.stage in ('fbx','ue'):required.append(blender)
    if args.stage=='ue':required.append(exe)
    for f in required:
        if not f.is_file():p.error('Missing '+str(f))
    if not args.after and out.exists():p.error('Choose a new output directory')
    if out==maps or maps in out.parents:p.error('Keep outputs outside maps')
    if morph and (out==texture or texture in out.parents):p.error('Keep outputs outside texture')
    logs=out/'logs'
    logs.mkdir(parents=True, exist_ok=bool(args.after))
    game=out/'game'
    neutral=out/'neutral' if morph else game
    ue=out/'ue'
    tools=here/'Template/MCP/mesh'
    status={'driver':args.driver,'input_sha256':sha(src),'eyes_sha256':sha(maps/'eyes.json'),'strength':args.strength,'phases':[]}
    if args.after:
        # 仅复用同一次任务的已验证中间文件，防止换角色后串用网格或眼睛标定。
        previous = read(out/'run.json')
        for field in ('driver','input_sha256','eyes_sha256','strength'):
            if previous[field] != status[field]:
                raise ValueError('Changed build parameter: '+field)
        status = previous
        if status.get('prepared_sha256') != sha(neutral/'Aoi.glb'):
            raise ValueError('Neutral mesh changed')
        if args.after in ('glb','fbx') and sha(game/'Aoi.glb') != status['glb_sha256']:
            raise ValueError('Game mesh changed')
        if args.after == 'fbx' and sha(ue/'Aoi.fbx') != status['fbx_sha256']:
            raise ValueError('FBX changed')
    def save():
        (out/'run.json').write_text(json.dumps(status,ensure_ascii=False,indent=2),encoding='utf8')
    def run(name,argv):
        print('Running',name,flush=True)
        std=logs/(name+'.txt')
        with std.open('wb') as f:
            result=subprocess.run(list(map(str,argv)),stdout=f,stderr=subprocess.STDOUT,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0),cwd=out)
        status['phases'].append(dict(stage=name,code=result.returncode))
        save()
        if result.returncode: raise RuntimeError('Check '+str(std)+' and '+name+'.log')
    if not args.after and args.reference:
        status['strength']=None
        status['reference']=True
        neutral.mkdir()
        shutil.copy2(src,neutral/'Aoi.glb')
    elif not args.after:
        run('normals',[sys.executable,'-B',tools/'fix.py','--input',src,'--eyes',maps/'eyes.json','--out',neutral,'--strength',args.strength])
    if not args.after:
        status['prepared_sha256'] = sha(neutral/'Aoi.glb')
        save()
    if args.stage == 'normals':
        return
    if morph:
        status['neutral_sha256']=sha(neutral/'Aoi.glb')
        if args.after not in ('glb','fbx'):
            run('shapes',[sys.executable,'-B','-X','utf8',here.parent/'shapes.py','--input',neutral/'Aoi.glb','--texture',texture,'--out',game])
        shape=read(game/'shapes.json')
        keys=set(shape['keys'])
        if not (DRIVEN|EXTRA|MANUAL)<=keys or not (game/'AutoFace.png').is_file():
            raise RuntimeError('Missing morph targets or face atlas. Check game/shapes.json')
        status.update(shape_count=len(keys),shape_names=list(shape['keys']),runtime_channels=len(DRIVEN))
    status['glb_sha256']=sha(game/'Aoi.glb')
    if morph and (shape['glb_sha256']!=status['glb_sha256'] or shape['source_sha256']!=status['neutral_sha256']):
        raise RuntimeError('Morph source or output hash mismatch')
    save()
    if args.stage=='glb':return
    head=[blender,'--background','--factory-startup','--disable-autoexec','--python-exit-code','1','-P']
    if args.after != 'fbx':
        if morph:
            run('export',head+[here/'convert.py','--',game/'Aoi.glb',ue])
            fbx=read(ue/'ue.json')
            if fbx['shape_count']!=len(keys) or set(fbx['shape_names'])!=keys or fbx['glb_sha256']!=status['glb_sha256']:
                raise RuntimeError('Morph FBX does not match the game GLB')
            if sha(ue/'AutoFace.png')!=sha(game/'AutoFace.png'):
                raise RuntimeError('Unexpected AutoFace atlas in FBX export')
            status.update(fbx_shape_count=fbx['shape_count'],fbx_sha256=fbx['fbx_sha256'])
            save()
        else:
            run('export',head+[tools/'ue_export.py','--',game,ue])
            if not args.reference:run('audit',head+[tools/'audit_fbx.py','--',src,game/'Aoi.glb',ue/'Aoi.fbx'])
        status['fbx_sha256'] = sha(ue/'Aoi.fbx')
        save()
    if args.stage=='fbx':return
    (out/'ueinputs').mkdir()
    for name in inputs:shutil.copy2(maps/name,out/'ueinputs'/name)
    if morph:shutil.copy2(game/'AutoFace.png',out/'ueinputs/T_Skin.png')
    shutil.copy2(ue/'Aoi.fbx',out/'ueinputs/SK_Aoi.fbx')
    shutil.copytree(here/('shape_source' if morph else 'source'),out/'source')
    studio=out/'Studio'
    (studio/'Config').mkdir(parents=True)
    (studio/'Content').mkdir()
    shutil.copytree(here/'VRM4U',studio/'Plugins/VRM4U')
    project=studio/'Studio.uproject'
    project.write_text(json.dumps(dict(FileVersion=3,EngineAssociation='5.8',Plugins=[dict(Name=k,Enabled=True) for k in ['PythonScriptPlugin','EditorScriptingUtilities','VRM4U']])))
    (studio/'Config/DefaultEngine.ini').write_text('[ConsoleVariables]\nInterchange.FeatureFlags.Import.FBX=False\n')
    flags=['-unattended','-nop4','-nosound','-nosplash','-noanalytics','-NoLiveCoding','-NoCrashDialog','-NoSourceControl','-ddc=InstalledNoZenLocalFallback']
    for name in ['materials','presets','mesh','backdrop','toon','tune','check']:
        log=logs/(name+'.log')
        run(name,[exe,project,'-run=pythonscript','-script='+str(out/'source'/(name+'.py')),'-nullrhi',*flags,'-abslog='+str(log)])
        if name=='mesh' and 'AOI_RECOMPUTE False' not in log.read_text('utf8',errors='replace'):
            raise RuntimeError('Imported normals not confirmed')
        if name=='mesh' and morph:
            report=read(logs/'morphs.json')
            verify_import(report,keys)
            status.update(ue_shape_count=report['count'],runtime_verified=False)
            save()
    app=out/'AoiLab'
    shutil.copytree(here/'Template',app)
    shutil.copy2(maps/'eyes.json',app/'MCP/eyes.json')
    shutil.copy2(maps/'portrait.ini',app/'Config/DefaultGame.ini')
    shutil.copytree(studio/'Content/Aoi',app/'Content/Aoi')
    plugin=app/'Plugins/VRM4U'
    plugin.mkdir(parents=True)
    for f in ['VRM4U.uplugin','LICENSE.txt']:shutil.copy2(here/'VRM4U'/f,plugin/f)
    deps=json.loads((logs/'tune.json').read_text())['dependencies']
    status['vrm4u_packages']=0
    for uri in deps:
        if uri.startswith('/VRM4U/'):
            asset=Path('Content')/(uri.removeprefix('/VRM4U/')+'.uasset')
            (plugin/asset).parent.mkdir(exist_ok=True,parents=True)
            shutil.copy2(here/'VRM4U'/asset,plugin/asset)
            status['vrm4u_packages']+=1
    save()
    if args.qa:
        log=logs/'preview.log'
        run('preview',[exe,app/'AoiLab.uproject','-game','-windowed','-ResX=1600','-ResY=1000','-ForceRes','-d3d11','-NoVSync','-NoScreenMessages','-AoiQA',*flags,'-abslog='+str(log)])
        proof=app/'Saved/Proof'
        text=log.read_text('utf8',errors='replace')
        if morph:
            n=verify_runtime(text,status['ue_shape_count'])
            if 'AOI_CORRECTIVES enabled=1 matched=18' not in text or 'AOI_MANUAL matched=5' not in text:
                raise RuntimeError('Regional expression layers not bound. Check logs/preview.log')
            status.update(runtime_verified=True,runtime_bindings=n,correctives=len(EXTRA),manual=len(MANUAL))
        for mode in ['MToon','Custom']:
            if len(list(proof.glob(mode+'_*.png')))!=26 or 'AOI_STYLE '+mode not in text:raise RuntimeError('Missing '+mode+' captures')
        if '_FRAME eyes ' not in text or '_NO_FRAME' in text or 'AOI_BIND_FAILED' in text or 'Failed to compile Material' in text or 'AOI_MISSING_TOON' in text:raise RuntimeError('Material error')
        status['checked_frames']=52
    save()
    print('Ready',app,flush=True)
if __name__=='__main__':main()
