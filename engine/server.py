"""Local MCP for A-pose GLB processing. One source file per registration."""
import argparse, subprocess, sys, os, uuid, json, threading
from pathlib import Path
from typing import Literal, Annotated
from pydantic import Field
from mcp.server.fastmcp import FastMCP
root=Path(__file__).resolve().parent
app=FastMCP('facelab-single')
busy=threading.Lock()

@app.tool()
def face_asset_info()->dict:
    """Show the registered input, available local tools and current build status."""
    return dict(source=str(source),is_glb=source.is_file() and source.suffix.lower()=='.glb',
                blender=blender.is_file(),ue=(engine/'Engine/Binaries/Win64/UnrealEditor-Cmd.exe').is_file(),
                busy=busy.locked(),out=str(runs),front=str(front) if front else None,
                drivers=['material','morph'],default_driver='material')

@app.tool()
def face_asset_build(stage:Literal['partition','texture','glb','fbx','ue']='partition',strength:float=1.,qa:bool=False,
                     chin:Annotated[float,Field(ge=0,le=1,strict=True)]=0.0,
                     driver:Literal['material','morph']='material')->dict:
    """Create an isolated build. For glb/fbx/ue, choose material for dynamic UE shading or morph for mesh shape keys. chin rounds the jaw, 0 preserves the original. QA needs UE and verifies runtime bindings. Check review and summary."""
    if driver not in ('material','morph'):raise ValueError('Unknown face driver')
    if not 0<=chin<=1:raise ValueError('chin must be within [0,1]')
    if not 0<strength<=1 or (qa and stage!='ue'):raise ValueError('Bad strength or QA stage')
    if not busy.acquire(blocking=False):raise RuntimeError('Already processing this registration')
    try:
        runs.mkdir(parents=True,exist_ok=True)
        token=uuid.uuid4().hex
        dest=runs/token
        cmd=[sys.executable,'-B','-X','utf8',root/'run.py','--input',source,'--out',dest,'--stage',stage,'--driver',driver,'--strength',str(strength),'--engine',engine,'--blender',blender]
        enabled=stage in ('glb','fbx','ue')
        if enabled:cmd.extend(['--chin',str(chin)])
        if qa:cmd.append('--qa')
        if front:cmd.extend(['--front',front])
        report=runs/(token+'.log')
        with report.open('xb') as f:
            proc=subprocess.run(list(map(str,cmd)),stdin=subprocess.DEVNULL,stdout=f,stderr=subprocess.STDOUT,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        status=dest/'summary.json'
        result=json.loads(status.read_text(encoding='utf8')) if status.is_file() else dict(state='failed')
        result.update(exit_code=proc.returncode,log=str(report),output=str(dest),driver_requested=driver,
                      chin_requested=chin,chin_effective=chin if enabled else 0.0)
        files=['partition/regions.png','chin/chin.json','chin/Aoi.glb','texture/views/front.png','texture/live/Eyes.blend',
               'export/game/Aoi.glb','export/game/shapes.json','export/game/AutoFace.png','export/game/normals.json',
               'export/neutral/Aoi.glb','export/neutral/normals.json','export/ue/Aoi.fbx','export/ue/ue.json',
               'export/run.json','export/logs/morphs.json','export/AoiLab/AoiLab.uproject','export/AoiLab/Saved/Proof/MToon_Neutral.png']
        result['files']=[str(dest/n) for n in files if (dest/n).is_file()]
        return result
    finally:busy.release()
if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('--input',type=Path,required=True)
    p.add_argument('--front',type=Path,help='Optional registered front drawing')
    p.add_argument('--runs',type=Path,required=True)
    p.add_argument('--blender',type=Path,default='C:/Program Files/Blender Foundation/Blender 5.2/blender.exe')
    p.add_argument('--engine',type=Path,default=os.getenv('UE_ROOT','D:/UE_5.8'))
    a=p.parse_args()
    source=a.input.resolve(strict=True);runs=a.runs.resolve()
    front=a.front.resolve(strict=True) if a.front else None
    engine=a.engine.resolve();blender=a.blender.resolve()
    app.run(transport='stdio')
