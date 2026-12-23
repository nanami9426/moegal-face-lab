"""Offline single-subject anime face inference. See detector/README.md and models/manifest.json."""
from pathlib import Path
import argparse
import hashlib
import json
import cv2
import numpy as np
import onnxruntime as ort

MODELS = Path(__file__).resolve().parent / "models"
# Official hysts YOLOv3 model geometry, listed coarse to fine.
ANCHORS = np.asarray([[(116, 90), (156, 198), (373, 326)],
                      [(30, 61), (62, 45), (59, 119)],
                      [(10, 13), (16, 30), (33, 23)]], dtype=np.float32)
MIRROR = [4,3,2,1,0, 10,9,8,7,6,5, 19,18,17,22,21,20, 13,12,11,16,15,14, 23,26,25,24,27]
ORDER = ["jaw_left", "jaw_left_lower", "chin", "jaw_right_lower", "jaw_right",
         "left_brow_outer", "left_brow_middle", "left_brow_inner",
         "right_brow_inner", "right_brow_middle", "right_brow_outer",
         "left_upper_outer", "left_upper_middle", "left_upper_inner",
         "left_lower_outer", "left_lower_middle", "left_lower_inner",
         "right_upper_inner", "right_upper_middle", "right_upper_outer",
         "right_lower_inner", "right_lower_middle", "right_lower_outer",
         "nose", "mouth_left", "lip_upper", "mouth_right", "lip_lower"]


def session(net):
    model = MODELS / (net + ".onnx")
    manifest = json.loads((MODELS / "manifest.json").read_text(encoding="utf-8"))
    with model.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != manifest["models"][net]["onnx_sha256"]:
            raise ValueError(f"Model hash mismatch for {model}")
    opts = ort.SessionOptions()
    opts.intra_op_num_threads = 4
    return ort.InferenceSession(str(model), providers=["CPUExecutionProvider"], sess_options=opts)


def forward(net, rgb):
    batch = np.ascontiguousarray(rgb.transpose(2, 0, 1)[None], dtype=np.float32)
    return net.run(None, {"rgb": batch})


def sigmoid(data):
    return 1 / (1 + np.exp(-np.clip(data, -80, 80)))


def locate(rgb, net):
    """Return the highest scoring detection. NMS keeps this box unchanged."""
    h, w = rgb.shape[:2]
    wh = np.asarray([w, h])
    scaled = np.maximum(1, (wh * (608 / max(w, h)) + .5).astype(int))
    scale = (scaled / wh).astype(np.float32)
    padded = np.zeros(tuple(((scaled[::-1] + 31) // 32) * 32) + (3,), np.float32)
    padded[:scaled[1], :scaled[0]] = cv2.resize(rgb, tuple(scaled)).astype(np.float32) / 255
    best = None
    for layer, stride, anchors in zip(forward(net, padded), (32, 16, 8), ANCHORS, strict=True):
        head = layer[0].transpose(1, 2, 0).reshape(*layer.shape[2:], 3, 6)
        conf, cls = np.moveaxis(sigmoid(head[..., 4:]), -1, 0)
        scores = np.where((conf >= .005) & (cls > .05), conf * cls, 0)
        iy, ix, anchor = np.unravel_index(scores.argmax(), scores.shape)
        score = float(scores[iy, ix, anchor])
        if score <= 0 or (best is not None and score <= best[1]):
            continue
        box = head[iy, ix, anchor, :4]
        center = (np.asarray((ix, iy), np.float32) + sigmoid(box[:2])) * stride
        half = np.exp(box[2:]) * anchors[anchor] / 2
        low, high = (center - half) / scale, (center + half) / scale
        mid = (high + low) * .5
        spread = (high - low + 1) * 1.1 * .5
        best = (np.r_[mid - spread, mid + spread], score)
    if best is None:
        raise ValueError("No anime face detected in input")
    return best


def decode(heat):
    """DARK refinement. Scores are pre-blur heatmap peaks, not probabilities."""
    y, x = np.unravel_index(heat.argmax(), heat.shape)
    peak = heat[y, x]
    if peak <= 0:
        raise ValueError("No positive landmark heatmap peak")
    xy = np.array([x, y], np.float32)
    if 2 <= x < heat.shape[1]-2 and 2 <= y < heat.shape[0]-2:
        blur = cv2.GaussianBlur(heat, (11, 11), 0, borderType=cv2.BORDER_CONSTANT)
        patch = np.log(np.maximum(blur[y-2:y+3, x-2:x+3] * (peak / blur.max()), 1e-10))
        gradient = np.array([patch[2, 3]-patch[2, 1], patch[3, 2]-patch[1, 2]]) / 2
        cross = patch[3, 3]-patch[1, 3]-patch[3, 1]+patch[1, 1]
        hessian = np.array([[patch[2, 4]-2*patch[2, 2]+patch[2, 0], cross],
                            [cross, patch[4, 2]-2*patch[2, 2]+patch[0, 2]]]) / 4
        try:
            xy -= np.linalg.solve(hessian, gradient)
        except np.linalg.LinAlgError:
            pass
    return xy, peak


def landmarks(rgb, bbox, net):
    span = bbox[2:] - bbox[:2]
    center = bbox[:2] + span / 2
    size = span.max() / 200 * 1.25 * 200
    src = np.array([center, center - (0, size/2), center - size/2], np.float32)
    dst = np.array([[128,128], [128,0], [0,0]], np.float32)
    crop = cv2.warpAffine(rgb, cv2.getAffineTransform(src, dst), (256, 256))
    data = crop.astype(np.float32) / 255
    data -= np.array([.485, .456, .406], np.float32)
    data /= np.array([.229, .224, .225], np.float32)
    base = forward(net, data)[0][0]
    reflected = forward(net, data[:, ::-1])[0][0, MIRROR, :, ::-1]
    reflected[:, :, 1:] = reflected[:, :, :-1].copy()
    points = []
    for heat in (base + reflected) * .5:
        xy, value = decode(heat)
        x, y = xy * (size/64) + center - size/2
        points.append([float(x), float(y), float(value)])
    return points


def detect(path):
    raw = np.fromfile(path, np.uint8)
    rgb = cv2.imdecode(raw, cv2.IMREAD_COLOR_RGB)
    if rgb is None:
        raise ValueError(f"Could not read image {path}")
    box, confidence = locate(rgb, session("yolov3"))
    points = landmarks(rgb, box, session("hrnetv2"))
    return {"bbox": box.tolist(), "score": confidence, "points": points,
            "order": ORDER, "coordinates": "image pixels, top-left origin, x right, y down; viewer sides",
            "size": [rgb.shape[1], rgb.shape[0]], "image_sha256": hashlib.sha256(raw).hexdigest()}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    if args.output.resolve() == args.input.resolve() or args.output.suffix.lower() != ".json":
        parser.error("Choose a separate .json output")
    result = detect(args.input)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    print(json.dumps({"score": result["score"], "bbox": result["bbox"], "points": len(result["points"])}))
