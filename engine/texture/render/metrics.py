"""Compare the gaze on/off stills with the unchanged MToon renders."""
from pathlib import Path
import argparse
import json

import numpy as np
from PIL import Image


def read(path):
    with Image.open(path) as image:
        return np.asarray(image.convert('RGB'), dtype=np.int16)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('neutral_views', type=Path)
    parser.add_argument('eye_output', type=Path)
    parser.add_argument('--report', type=Path)
    args = parser.parse_args()
    folder = args.eye_output / 'review'
    results = {}
    for path in sorted(folder.glob('*_on.png')):
        name = path.stem[:-3]
        on = read(path)
        off = read(folder / (name + '_off.png'))
        original = read(args.neutral_views / (name + '.png'))
        delta = np.abs(on - off)
        old = np.abs(original - off)
        ys, xs = np.nonzero(np.max(delta, axis=-1) > 3)
        results[name] = dict(max_static=int(old.max()), mean_static=float(old.mean()),
            max_change=int(delta.max()), mean_change=float(delta.mean()), changed_over_3=len(ys),
            bbox_over_3=None if not len(xs) else list(map(int, [xs.min(), ys.min(), xs.max(), ys.max()])))
    if not {'front', 'right'}.issubset(results):
        raise ValueError('Run make_eyes.py with --review to generate the required images.')
    text = json.dumps(results, indent=2)
    print(text)
    if args.report:
        if args.report.suffix.lower() != '.json':
            raise ValueError('Expected a JSON report path.')
        args.report.parent.mkdir(exist_ok=True, parents=True)
        args.report.write_text(text + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()
