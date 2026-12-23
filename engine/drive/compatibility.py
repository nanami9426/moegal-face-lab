"""Check two independently generated UE input runs and a repeat build of the second."""
import json
import argparse
from pathlib import Path
from drive import sha, TARGETS


def read(path):
    return json.loads(path.read_bytes())


def digests(folder):
    return {name:sha(folder/name) for name in TARGETS}


def summary(folder):
    build=read(folder/'build.json')
    test=read(folder/'validation.json')
    if digests(folder/'ueinputs')!=build['sha256'] or test['output_sha256']!=build['sha256']:
        raise ValueError('Run files differ from recorded data')
    return dict(files_sha256=build['sha256'],driver=test['driver'],atlas_px=build['atlas_px'],
                pose_count=len(test['poses']),checks=test['checks'],
                neutral_vs_texture_roi_rgb=test['neutral_vs_texture_roi_rgb'])


def compare(first,second,replay,reference,out,initial=None):
    a=read(first/'build.json')
    b=read(second/'build.json')
    c=read(replay/'build.json')
    if not a['code_sha256']==b['code_sha256']==c['code_sha256']:
        raise ValueError('Generator version mismatch')
    if a['sha256']!=digests(reference):
        raise ValueError('First character differs from the reference')
    if not b['sha256']==c['sha256']==digests(replay/'ueinputs'):
        raise ValueError('Second character repeat build changed')
    report=dict(generator_hashes=a['code_sha256'],
           first_character_replay_byte_matches_reference=True, first_character=summary(first),
           second_character_repeated_build_identical=True, second_character=summary(second),
           different_outputs_by_character=[k for k in TARGETS if a['sha256'][k]!=b['sha256'][k]])
    if initial:
        old=read(initial/'build.json')
        report['changed_after_texture_revision']=[k for k in TARGETS if b['sha256'][k]!=old['sha256'][k]]
    out.write_text(json.dumps(report,indent=2)+'\n',encoding='utf8')
    print(json.dumps(report['different_outputs_by_character']))


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ['first','second','replay','reference','initial','out']:
        parser.add_argument('--'+name,type=Path,required=name!='initial')
    compare(**vars(parser.parse_args()))
