"""Local stdio MCP for one registered game GLB. Each operation uses an isolated new directory."""
import argparse
import asyncio
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import uuid

from mcp.server.lowlevel import Server
from mcp.server.stdio import stdio_server
from mcp.types import Tool, ToolAnnotations

CLI = Path(__file__).resolve().with_name('chin.py')


def sha(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream,'sha256').hexdigest()


def local(value):
    p=Path(value).expanduser()
    if str(p).startswith(('\\\\','//')):
        raise ValueError('Expected a local path')
    p=p.resolve()
    if str(p).startswith(('\\\\','//')):
        raise ValueError('Use a local drive')
    return p


async def serve(source, runs, partition=None):
    app=Server('face-lab-chin')
    queue=asyncio.Lock()

    def check():
        if source.resolve()!=source or not source.is_file() or source.suffix.lower()!='.glb':
            raise ValueError('The registered game GLB is unavailable')
        if partition and (partition.resolve()!=partition or not partition.is_dir()):
            raise ValueError('The registered partition folder is unavailable')
        if runs.resolve()!=runs or (runs.exists() and not runs.is_dir()):
            raise ValueError('The registered output root is unavailable')
        if partition and runs.is_relative_to(partition):
            raise ValueError('Use a separate output root outside the partition directory')

    check()

    @app.list_tools()
    async def tools():
        flags=ToolAnnotations(readOnlyHint=False,destructiveHint=False,idempotentHint=False,openWorldHint=False)
        return [
            Tool(name='chin_analyze',description='Measure the registered jaw. Write a fresh local chin.json only.',
                 inputSchema=dict(type='object',properties={},additionalProperties=False),annotations=flags),
            Tool(name='chin_round',description='Round the registered jaw. Write Aoi.glb and chin.json to a fresh local run.',
                 inputSchema=dict(type='object',additionalProperties=False,properties=dict(
                     strength=dict(type='number',minimum=0,maximum=1,default=1.0))),annotations=flags),
        ]

    @app.call_tool(validate_input=True)
    async def call(name,arguments):
        analyze=name=='chin_analyze'
        if name not in ('chin_analyze','chin_round') or set(arguments).difference(() if analyze else ('strength',)):
            raise ValueError('Unknown tool or argument')
        strength=arguments.get('strength',1.0)
        if type(strength) not in (float,int) or not 0<=strength<=1:
            raise ValueError('Expected strength in [0,1]')
        async with queue:
            check()
            if not CLI.is_file() or CLI.resolve()!=CLI:
                raise FileNotFoundError(CLI)
            runs.mkdir(parents=True,exist_ok=True)
            token=uuid.uuid4().hex
            dest=runs/token
            if dest.exists() or dest.resolve()!=dest:
                raise FileExistsError(dest)
            log=runs/(token+'.log')
            original=sha(source)
            command=[sys.executable,'-B','-X','utf8',CLI,'--input',source,'--out',dest,
                     '--strength',str(float(strength))]
            if partition:
                command+=['--partition',partition]
            if analyze:
                command+=['--analyze']
            with log.open('xb') as stream:
                child=await asyncio.create_subprocess_exec(*map(str,command),stdin=subprocess.DEVNULL,
                    stdout=stream,stderr=subprocess.STDOUT,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
                try:
                    code=await asyncio.wait_for(child.wait(),timeout=600)
                except (TimeoutError,asyncio.CancelledError):
                    if child.returncode is None:
                        try:
                            child.kill()
                        except ProcessLookupError:
                            pass
                        await child.wait()
                    raise
            check()
            if sha(source)!=original:
                raise RuntimeError('The registered input changed during processing')
            if code:
                raise RuntimeError(f'chin.py failed with code {code}. See {log}')
            report=dest/'chin.json'
            model=dest/'Aoi.glb'
            if report.resolve()!=report or not report.is_file():
                raise RuntimeError(f'Missing chin.json. See {log}')
            if analyze and model.exists():
                raise RuntimeError('Unexpected GLB in analyze mode')
            if not analyze and (model.resolve()!=model or not model.is_file() or not model.stat().st_size):
                raise RuntimeError(f'Missing Aoi.glb. See {log}')
            return dict(output=str(dest),log=str(log),input_sha256=original,report=str(report),
                        chin=json.loads(report.read_bytes()),analyze=analyze,
                        strength=None if analyze else float(strength),
                        glb=None if analyze else str(model),glb_sha256=None if analyze else sha(model))

    async with stdio_server() as (reader,writer):
        await app.run(reader,writer,app.create_initialization_options())


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--input',type=local,required=True)
    p.add_argument('--runs',type=local,required=True)
    p.add_argument('--partition',type=local)
    a=p.parse_args()
    asyncio.run(serve(a.input,a.runs,a.partition))

