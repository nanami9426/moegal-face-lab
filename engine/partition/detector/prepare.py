"""One-time export from hysts' published safetensors. This script never opens a user image."""
from pathlib import Path
from urllib.request import urlopen
from importlib.metadata import version
import hashlib
import json
import shutil
import subprocess

import torch
from anime_face_detector._face import load_face_detector
from anime_face_detector._landmark import load_landmark_model

ROOT = Path(__file__).resolve().parent
MODELS = ROOT / 'models'
SOURCE = ROOT / 'weights'
PINS = {
    'hrnetv2': ('9b3435248b26aeb82e2a8578fe9d86d5d57158af',
                'e71271376406a743c01528a0460637fcc06e72aeeea583f85007cc72dc8b7a4a'),
    'yolov3': ('afdd4226a79ae8bb81f334dbcffd34f8cc000c38',
               '23bbc708146bcbc1c910f00fe152adbc70d7658d875a0121eaf4ee61d978b2c4'),
}


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def fetch(name):
    revision, expected = PINS[name]
    url = f'https://huggingface.co/hysts/anime-face-detector-{name}/resolve/{revision}/model.safetensors'
    target = SOURCE / (name + '.safetensors')
    if not target.exists():
        temp = target.with_suffix('.part')
        curl = shutil.which("curl")
        if curl:
            subprocess.run([curl, "-fsSL", "--proto", "=https", "--retry", "3", "--retry-all-errors",
                            "--connect-timeout", "25", "--max-time", "600", url, "-o", str(temp)], check=True)
        else:
            with urlopen(url, timeout=180) as response, temp.open('wb') as out:
                shutil.copyfileobj(response, out)
        if digest(temp) != expected:
            raise ValueError(f'Unexpected SHA-256 for {url}')
        temp.replace(target)
    elif digest(target) != expected:
        raise ValueError(f'Wrong cached checkpoint {target}')
    return target, url


class Networks(torch.nn.Module):
    def __init__(self, name, checkpoint):
        super().__init__()
        self.name = name
        self.net = (load_face_detector(name, str(checkpoint)) if name == 'yolov3'
                    else load_landmark_model(str(checkpoint)))

    def forward(self, image):
        features = self.net.backbone(image)
        if self.name == 'yolov3':
            return self.net.bbox_head(self.net.neck(features))[0]
        return self.net.keypoint_head(features)


def convert(name):
    checkpoint, url = fetch(name)
    model = Networks(name, checkpoint).eval()
    outputs, dynamic, size = ['heatmap'], None, 256
    if name == 'yolov3':
        size = 608
        outputs = ['stride32', 'stride16', 'stride8']
        dynamic = {key: {2: 'height_' + key, 3: 'width_' + key} for key in ['rgb', *outputs]}
    target = MODELS / (name + '.onnx')
    temp = target.with_suffix('.part')
    with torch.inference_mode():
        torch.onnx.export(model, torch.zeros(1, 3, size, size), str(temp),
                          input_names=['rgb'], output_names=outputs, opset_version=17,
                          dynamic_axes=dynamic, dynamo=False)
    temp.replace(target)
    record = dict(source=url, source_sha256=PINS[name][1], onnx_sha256=digest(target), bytes=target.stat().st_size)
    print(name, record, flush=True)
    return record


if __name__ == '__main__':
    torch.set_num_threads(4)
    MODELS.mkdir(exist_ok=True)
    SOURCE.mkdir(exist_ok=True)
    metadata = {'opset': 17, 'exporter': {pkg: version(pkg) for pkg in
                ['anime-face-detector', 'torch', 'torchvision', 'onnx', 'safetensors']}}
    metadata['models'] = {name: convert(name) for name in PINS}
    (MODELS / 'manifest.json').write_text(json.dumps(metadata, indent=2) + '\n', encoding='utf-8')


