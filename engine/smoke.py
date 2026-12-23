"""Real stdio MCP build check. Defaults to partition. Use --stage glb --driver morph for mesh keys."""
import argparse, asyncio, sys, json, hashlib
from datetime import timedelta
from pathlib import Path
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


def sha(p):
    with p.open('rb') as f:
        return hashlib.file_digest(f,'sha256').hexdigest()


async def test(src, runs, stage='partition', chin=0., front=None, blender=None, engine=None, driver='material'):
    source_sha=sha(src)
    args=['-B','-X','utf8',str(Path(__file__).resolve().with_name('server.py')),
          '--input',str(src.resolve()),'--runs',str(runs.resolve())]
    for name,value in [('front',front),('blender',blender),('engine',engine)]:
        if value:
            args += ['--'+name,str(value.resolve())]
    opts=StdioServerParameters(command=sys.executable,args=args)
    async with stdio_client(opts) as rw:
        async with ClientSession(*rw) as client:
            await client.initialize()
            tools={t.name:t for t in (await client.list_tools()).tools}
            assert sorted(tools)==['face_asset_build','face_asset_info']
            field=tools['face_asset_build'].inputSchema['properties']['chin']
            assert field['default']==field['minimum']==0 and field['maximum']==1
            selector=tools['face_asset_build'].inputSchema['properties']['driver']
            assert selector['default']=='material' and set(selector['enum'])=={'material','morph'}
            assert not (await client.call_tool('face_asset_info',{})).isError
            assert (await client.call_tool('face_asset_build',dict(stage='partition',driver='invalid'))).isError
            for invalid in [-.01,1.01]:
                assert (await client.call_tool('face_asset_build',dict(stage='partition',chin=invalid))).isError
            result=await client.call_tool('face_asset_build',dict(stage=stage,chin=chin,driver=driver,qa=(stage=='ue')),
                                          read_timeout_seconds=timedelta(seconds=1800))
            if result.isError:
                raise RuntimeError(str(result.content))
            data=result.structuredContent or json.loads(result.content[0].text)
            if 'output' not in data:
                data=json.loads(result.content[0].text)
    assert data['state'] in ('ok','review') and data['exit_code']==0, data
    assert data['input_sha256']==source_sha==sha(src)
    dest=Path(data['output']).resolve()
    assert dest.parent==runs.resolve()
    assert data['chin_requested']==chin
    assert data['driver_requested']==data['driver']==driver
    assert data['chin_effective']==(chin if stage in ('glb','fbx','ue') else 0)
    if stage in ('glb','fbx','ue'):
        assert sha(dest/'export/game/Aoi.glb')==data['glb_sha256']
        export=dest/'export'
        if driver=='morph':
            shape=json.loads((export/'game/shapes.json').read_bytes())
            assert shape['glb_sha256']==data['glb_sha256']
            assert data['neutral_sha256']==shape['source_sha256']==sha(export/'neutral/Aoi.glb')
            assert json.loads((export/'neutral/normals.json').read_bytes())['result_sha256']==data['neutral_sha256']
            assert (export/'game/AutoFace.png').is_file()
            assert data['shape_count']==len(shape['keys'])>=data['runtime_channels']==15
            if stage in ('fbx','ue'):
                assert data['fbx_shape_count']==data['shape_count']
                assert sha(export/'ue/AutoFace.png')==sha(export/'game/AutoFace.png')
            if stage=='ue':
                assert data['ue_shape_count']==data['shape_count'] and data['runtime_verified']
                assert data['runtime_bindings']>=1 and (export/'logs/morphs.json').is_file()
                assert sha(export/'ueinputs/T_Skin.png')==sha(export/'game/AutoFace.png')
        else:
            assert (export/'game/normals.json').is_file() and not (export/'game/shapes.json').exists()
    print(json.dumps(dict(tools=sorted(tools),source_sha256=source_sha,state=data['state'],
        review=data['review'],labels_sha256=sha(dest/'partition/labels.png'),stage=stage,
        output=str(dest),chin_requested=chin,chin_effective=data['chin_effective'],
        driver=driver,shape_count=data.get('shape_count'),runtime_verified=data.get('runtime_verified'),
        invalid_strengths_rejected=True,invalid_driver_rejected=True),indent=2))


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('src',type=Path)
    p.add_argument('runs',type=Path)
    p.add_argument('--stage',choices=['partition','texture','glb','fbx','ue'],default='partition')
    p.add_argument('--driver',choices=['material','morph'],default='material')
    p.add_argument('--chin',type=float,default=0.)
    for key in ('front','blender','engine'):
        p.add_argument('--'+key,type=Path)
    asyncio.run(test(**vars(p.parse_args())))
