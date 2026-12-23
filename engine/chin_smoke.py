"""Actual local stdio test. Analyze, then round the registered game GLB."""
import argparse
import asyncio
from datetime import timedelta
import hashlib
import json
from pathlib import Path
import sys

from mcp import ClientSession,StdioServerParameters
from mcp.client.stdio import stdio_client


def sha(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream,'sha256').hexdigest()


async def test(source,runs,partition,strength):
    sha0=sha(source)
    args=['-B','-X','utf8',str(Path(__file__).resolve().with_name('chin_server.py')),
          '--input',str(source.resolve()),'--runs',str(runs.resolve())]
    if partition:
        args+=['--partition',str(partition.resolve())]
    launch=StdioServerParameters(command=sys.executable,args=args)
    before=set(runs.iterdir()) if runs.exists() else set()
    results={}
    async with stdio_client(launch) as streams:
        async with ClientSession(*streams) as client:
            greeting=await client.initialize()
            tools={t.name:t for t in (await client.list_tools()).tools}
            assert sorted(tools)==['chin_analyze','chin_round']
            assert all(not tool.inputSchema['additionalProperties'] for tool in tools.values())
            for name,bad in [('chin_analyze',{'input':'override'}),('chin_round',{'out':'override'}),
                             ('chin_round',{'strength':-.1}),('chin_round',{'strength':1.01})]:
                assert (await client.call_tool(name,bad)).isError
            assert before==(set(runs.iterdir()) if runs.exists() else set())
            for name,params in [('chin_analyze',{}),('chin_round',{} if strength==1 else {'strength':strength})]:
                result=await client.call_tool(name,params,read_timeout_seconds=timedelta(seconds=660))
                if result.isError:
                    raise RuntimeError(str(result.content))
                data=result.structuredContent
                dest=Path(data['output']).resolve()
                assert dest.parent==runs.resolve() and dest not in before
                assert data['input_sha256']==sha0==sha(source)
                assert Path(data['report'])==dest/'chin.json'
                assert json.loads((dest/'chin.json').read_bytes())==data['chin']
                assert Path(data['log']).is_file()
                model=dest/'Aoi.glb'
                if name=='chin_analyze':
                    assert data['analyze'] and data['glb'] is None and not model.exists()
                else:
                    assert not data['analyze'] and data['strength']==strength
                    assert Path(data['glb'])==model and sha(model)==data['glb_sha256']
                    with model.open('rb') as stream:
                        assert stream.read(4)==b'glTF'
                results[name]={k:v for k,v in data.items() if k!='chin'}
    assert results['chin_analyze']['output']!=results['chin_round']['output']
    print(json.dumps(dict(server=greeting.serverInfo.name,protocol=greeting.protocolVersion,tools=sorted(tools),
          invalid_arguments_rejected=True,input_preserved=True,outputs=results),indent=2))


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--input',dest='source',type=Path,required=True)
    p.add_argument('--runs',type=Path,required=True)
    p.add_argument('--partition',type=Path)
    p.add_argument('--strength',type=float,default=1.0)
    asyncio.run(test(**vars(p.parse_args())))

