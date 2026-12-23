# 二次元正面人脸与 28 点检测

`detect.py` 读取单张模型正视图，输出得分最高的一张人脸。推理只使用本地 ONNX Runtime CPU、OpenCV 和 NumPy。脚本不联网，不读取模型坐标、参考图、标注或先前版本。输入建议为保留原贴图的近正面、单人、无遮挡渲染。

## 运行

以下 PowerShell 命令从本目录执行。已有依赖时可直接使用现有 Python。测试环境为 CPython 3.13.17、NumPy 2.5.5、opencv-python-headless 5.1.0.95、onnxruntime 1.32.0。

```powershell
uv venv --python 3.13 .run
uv pip install --python .run/Scripts/python.exe numpy==2.5.5 opencv-python-headless==5.1.0.95 onnxruntime==1.32.0
& .run/Scripts/python.exe detect.py INPUT.PNG DEST.json
```

复制 `detect.py` 与整个 `models/` 即可复用推理。若包内仅附模型清单，先按下文导出模型。Python 也可直接调用 `from detect import detect`，再执行 `result = detect(path)`。

## 字段与点序

- `bbox` 为 [x1, y1, x2, y2]，沿用 hysts 默认扩框。坐标以输入图片左上角为原点，单位为像素，向右为 x 正方向、向下为 y 正方向。扩框可能超出图像边界。
- `score` 是人脸检测分数。每个 `points[i]` 为 [x, y, 热图峰值]，峰值允许超过 1。未检出人脸时脚本报错退出。
- `order` 为下表对应的英文名称，所有左右指观察者所见的画面左右。角色自身的左右与之相反。
- `size` 给出宽、高，`image_sha256` 标识输入文件。模型哈希保存在 `models/manifest.json`。

| 索引，从 0 起 | 位置，按画面从左向右 |
| --- | --- |
| 0–4 | 左脸颊、左下颌、下巴、右下颌、右脸颊 |
| 5–7、8–10 | 左眉、右眉，每侧各 3 点 |
| 11–13、14–16 | 左眼上睑、左眼下睑，各 3 点 |
| 17–19、20–22 | 右眼上睑、右眼下睑，各 3 点 |
| 23 | 鼻 |
| 24、25、26、27 | 左嘴角、上唇中点、右嘴角、下唇中点 |

每组三点分别按左、中、右排列。若按顺时针连接眼睑，可用 11–12–13–16–15–14、17–18–19–22–21–20。28 点中没有瞳孔中心。发丝覆盖的眉眼、贴图上的睫毛和闭合嘴仍会产生推断点。三维分区需检查射线是否击中头发，并用局部表面或纹理细化边界。热图分数无法证明三维命中正确。

## 从官方权重重建及复核

采用 [hysts/anime-face-detector 0.1.0](https://pypi.org/project/anime-face-detector/0.1.0/) 的 [YOLOv3](https://huggingface.co/hysts/anime-face-detector-yolov3) 与 [HRNetV2](https://huggingface.co/hysts/anime-face-detector-hrnetv2)。原始实现见 [hysts 仓库](https://github.com/hysts/anime-face-detector/tree/98a9fb480fa04bdd96acbe4d98da191a898267f3)。两个官方模型页均标注 MIT。版权及许可见 `models/LICENSE-hysts.txt`。上游使用的 OpenMMLab 实现另见 [第三方许可说明](https://github.com/hysts/anime-face-detector/blob/98a9fb480fa04bdd96acbe4d98da191a898267f3/THIRD_PARTY_LICENSES.md)。

`prepare.py` 仅在本地缺少官方 safetensors 时联网下载固定修订版，按 Hugging Face LFS 的 SHA-256 校验后，调用原版模型导出 FP32 ONNX opset 17。此步骤不读取图片。临时环境的 PyTorch 只参与转换与对照。清单中的 ONNX 摘要来自本次导出，再导出时按实际文件重新生成。

```powershell
uv venv --python 3.13 .conv
uv pip install --python .conv/Scripts/python.exe anime-face-detector==0.1.0 torch==2.8.0 torchvision==0.23.0 onnx==1.19.1 safetensors==0.8.0 numpy==2.5.5 opencv-python-headless==5.1.0.95
& .conv/Scripts/python.exe prepare.py
& .run/Scripts/python.exe detect.py INPUT.PNG DEST.json
& .conv/Scripts/python.exe verify.py INPUT.PNG DEST.json
```

- YOLOv3 以 608 像素长边等比缩放，右侧及下侧补齐至 32 倍数。在单人场景取分数最高的框，这与单类别 NMS 的第一框一致。采用上游 1.1 倍扩框。
- HRNetV2 使用 1.25 倍正方形裁剪、256×256 输入、64×64 热图、左右翻转融合及 DARK 亚像素解码。以上均采用模型默认参数。
- 测试输入为 1536×1536 原始 GLB 正视渲染，文件 SHA-256 为 `91f962f96cae71c274f06870f3b94c02c123ee7c0e211f42aac38b708ec99f0a`。检测分数 0.999904，关键点峰值范围 0.8150–1.0185。两次 CPU 推理结果 JSON 逐字节一致。与同一图片的官方 PyTorch 参考输出相比，28 个点的最大二维欧氏距离为 0.01642 像素，详见 `parity.json`。这个差值衡量推理实现的一致性，实际定位误差仍需人工真值或几何检查评估。
若运行环境无法访问 Hugging Face，可直接复用完整的 `models/` 进行离线推理。需要在离线环境重建 ONNX 时，先将清单中两个固定修订版的 `model.safetensors` 分别保存为 `weights/yolov3.safetensors` 和 `weights/hrnetv2.safetensors`。依赖就绪后，`prepare.py` 优先读取本地文件并核验哈希。
