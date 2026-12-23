"""Capture a repeatable UE 5.8 exercise of the tongue and eyelids, 240 frames at 30 fps."""
import argparse, os, subprocess,re, json, hashlib
from pathlib import Path
from PIL import Image

def capture(app,engine,folder):
    app=app.resolve()
    folder.mkdir(parents=True,exist_ok=False)
    log=(folder/'ue.log').resolve()
    clip=app/'Saved/MixClip'
    if clip.exists() and any(clip.glob('*.png')):raise FileExistsError('Use a project with an empty Saved/MixClip')
    exe=engine.resolve()/'Engine/Binaries/Win64/UnrealEditor-Cmd.exe'
    flags='-game -windowed -ResX=1280 -ResY=800 -ForceRes -d3d11 -NoVSync -NoScreenMessages -unattended -nop4 -nosound -nosplash -noanalytics -NoLiveCoding -NoCrashDialog -NoSourceControl -ddc=InstalledNoZenLocalFallback -AoiMixClip -AoiToon=1'.split()
    with (folder/'stdout.txt').open('wb') as stream:
        subprocess.run([exe,app/'AoiLab.uproject',*flags,'-abslog='+str(log)],cwd=app,stdout=stream,stderr=subprocess.STDOUT,creationflags=subprocess.CREATE_NO_WINDOW,check=True,timeout=600)
    info=log.read_text(encoding='utf8',errors='replace')
    assert 'AOI_STYLE MToon' in info and 'AOI_MISSING_TOON' not in info
    assert 'AOI_BIND_FAILED' not in info and 'Failed to compile Material' not in info
    assert 'AOI_MANUAL matched=5' in info
    regions=('AOI_CORRECTIVES enabled=1 matched=18' in info)
    script=re.findall(r'AOI_MIX_FRAME (.*)',info)
    shots=re.findall(r'AOI_MORPH_SHOT Mix(\d{4})(.*)',info)
    assert len(script)==len(shots)==len(list(clip.glob('*.png')))==240, (len(script),len(shots))
    rows=[]
    for i,(num,readback) in enumerate(shots):
        assert i==int(num)==int(script[i][:4])
        with Image.open(clip/(num+'.png')) as im:
            assert im.size==(1280,800)
            im.verify()
        rows.append(dict(frame=i,command=script[i],targets={k:float(v) for k,v in re.findall(r'(\w+)=([0-9.]+)',readback)}))
    report=dict(fps=30,frames=len(rows),mtoon=True,regional_mix=regions,command_sha256=hashlib.sha256('\n'.join(script).encode()).hexdigest(),timeline=rows)
    (folder/'trace.json').write_text(json.dumps(report,indent=2),encoding='utf8')
    print(app,len(rows),regions,report['command_sha256'])
if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--app',required=True,type=Path,help='AoiLab directory containing AoiLab.uproject')
    p.add_argument('--engine',type=Path,default=Path(os.getenv('UE_ROOT','D:/UE_5.8')))
    p.add_argument('--out',required=True,type=Path)
    args=p.parse_args()
    capture(args.app,args.engine,args.out)