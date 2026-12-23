"""Optional comparison against the official CPU implementation. Run in the isolated export environment."""
from pathlib import Path
import argparse
import hashlib
import json
import cv2
import numpy as np
import torch
from anime_face_detector import LandmarkDetector


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('image', type=Path)
    parser.add_argument('prediction', type=Path)
    args = parser.parse_args()
    torch.set_num_threads(4)
    source = Path(__file__).resolve().parent / 'weights'
    detector = LandmarkDetector(source / 'hrnetv2.safetensors', 'yolov3',
                                source / 'yolov3.safetensors', device='cpu')
    raw = np.fromfile(args.image, np.uint8)
    pred = json.loads(args.prediction.read_text(encoding='utf-8'))
    if hashlib.sha256(raw).hexdigest() != pred['image_sha256']:
        raise ValueError('Input image differs from the prediction record')
    result = detector(cv2.imdecode(raw, cv2.IMREAD_COLOR))[0]
    gap = np.abs(result['keypoints'] - np.array(pred['points']))
    bbox_err = np.max(np.abs(result['bbox'][:4] - np.array(pred['bbox'])))
    print(json.dumps({
        'image_sha256': pred['image_sha256'],
        'reference': 'hysts/anime-face-detector 0.1.0 PyTorch CPU',
        'candidate': 'ONNX Runtime CPU',
        'count': int(len(gap)),
        'max_abs_bbox_px': float(bbox_err),
        'max_abs_xy_px': gap[:, :2].max(axis=0).tolist(),
        'max_l2_px': float(np.linalg.norm(gap[:, :2], axis=1).max()),
        'max_abs_heatmap_peak': float(gap[:, 2].max())
    }, indent=2))


if __name__ == '__main__':
    main()
