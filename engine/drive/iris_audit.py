"""Compare two iris fits on the exact same input pixels. No artist-provided coordinates."""
import argparse
from pathlib import Path
import json

from PIL import Image
import numpy as np
from drive import sha


def sample_counts(labels, eye, code):
    y,x=np.nonzero(labels==code)
    u=(x-eye['center'][0])/eye['radius']
    v=(y-eye['center'][1])/eye['radius']
    # Upper bound on the number of samples available to the texture sampler even after its fallback.
    return [int(((abs(v-layer)<.15)&(np.hypot(u,v)<.85)).sum())
            for layer in (-.71,-.36,-.08,.18,.42,.67)]


def compare(before,after,out):
    inputs={}
    for name in ['labels.png','exposed.png','features.json']:
        inputs[name]=sha(before/name)
        if inputs[name]!=sha(after/name):
            raise ValueError('Non-identical source '+name)
    labels=np.asarray(Image.open(before/'labels.png'))
    report=dict(inputs_sha256=inputs,normalized_band_heights=[-.71,-.36,-.08,.18,.42,.67])
    for k,folder in [('original', before),('exclude_enclosed_glints',after)]:
        data=json.loads((folder/'iris.json').read_bytes())
        for index,side in enumerate('RL',2):
            eye=data['iris_'+side]
            eye['fallback_window_counts']=sample_counts(labels,eye,index)
        report[k]=data
    out.write_text(json.dumps(report,indent=2)+'\n',encoding='utf8')
    print(json.dumps({mode:[eye['fallback_window_counts'][-1] for eye in report[mode].values()]
                      for mode in ('original','exclude_enclosed_glints')}))


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    for field in ('before','after','out'):
        parser.add_argument('--'+field,type=Path,required=True)
    compare(**vars(parser.parse_args()))
