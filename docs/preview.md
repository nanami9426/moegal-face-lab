# 预览 UE 面部动作

[Python 入口](../facelab/preview.py) 直接调用[模板中的 UE 预览实现](../engine/ue/Template/MCP/server.py)。CLI 和 MCP 可以共用同一个异步函数，无需单独启动预览服务。

## 运行条件

使用 Windows x64、UE 5.8 和已构建的 `AoiLab.uproject`。从项目根目录执行 Python，让解释器同时找到 `facelab` 和 `engine`。底层模块依赖 MCP SDK 和 Pillow，具体版本见[预览依赖](../engine/ue/Template/MCP/requirements.txt)。

调用方应固定可信的工程、引擎和输出目录。预览会启动本机工程，执行项目的本地模块。请使用可写的工作副本。工程会在 `Saved/Poses/` 中产生截图，FaceLab 另将结果复制到指定的 `runs` 目录。

## Python 调用

将示例路径替换为本机实际位置。

```python
import asyncio
import json
from pathlib import Path

from facelab.preview import PRESETS, preview

project = Path("workspace/AoiLab/AoiLab.uproject")
engine = Path("D:/UE_5.8")
runs = Path("workspace/previews")

result = asyncio.run(preview(
    project, engine, runs, "smile_talk", {"voice": "E", "strength": 0.8}
))
print(json.dumps(result, ensure_ascii=False, indent=2))
print(result["preview"])
```

已在异步环境中的 Agent 直接使用 `await preview(project, engine, runs, "compare", {"mood": "Joy", "voice": "A"})`。返回值是普通字典，包含绝对路径与参数，不包含图片数据或 Base64。

## 预设

单帧默认 MToon、取景范围 23、关闭视线跟随。预设由公开字典 `PRESETS` 提供，传入的 `options` 会覆盖本次调用的默认值。

| 预设 | 动作与机位 |
| --- | --- |
| `front` | 正面中性，省略预设名时使用 |
| `profile` | 水平角 −90°，传入 `{"yaw": 90}` 查看另一侧 |
| `eyes_half` | 角色双眼各闭合 50% |
| `smile_talk` | 微笑叠加 A 元音，输出单帧 |
| `wink` | 角色右眼单眨，正面观察时位于画面左侧 |
| `compare` | 一个工程内的同机位双风格对照，左侧 Custom，右侧 MToon。该预设不接受 `mode` |

## 可覆盖参数

| 参数 | 取值与含义 |
| --- | --- |
| `mode` | `mtoon` 或 `custom`，仅单图 |
| `mood`、`weight` | `Neutral`、`Joy`、`Angry`、`Sad`、`Surprise`、`Wink`。强度 0 至 1 |
| `voice`、`strength` | `Rest`、`A`、`I`、`U`、`E`、`O`。元音强度 0 至 1 |
| `blink_r`、`blink_l` | 角色右眼、左眼的额外闭眼量，分别为 0 至 1 |
| `yaw`、`pitch` | 水平角 −90° 至 90°，仰角 −45° 至 45° |
| `span`、`light`、`follow` | 取景范围 14 至 160，越小越近。灯光方位 0° 至 360°。视线跟随为布尔值 |
| `happy_eyes`、`jaw_open`、`tongue_up` | 形态键版的笑眼、张口、抬舌，分别为 0 至 1。抬舌自动配合张口。观察口腔时请使用 `voice="Rest"` |
| `iris_scale` | 形态键版的虹膜大小，−1 缩小，0 中性，1 放大 |

只接受底层预览的姿态参数。未知键、非法类型、非有限数和越界值都会在启动 UE 之前被拒绝。材质版不会响应形态键专用参数。严格侧面和自定义取景需要支持 `-AoiSpan` 与 ±90° 的当前相机模块。

## 输出与检查

每次运行创建 `runs/<id>/`。单图的 `preview` 指向 1280×800 的 `preview.png`，`request`、`result` 和 `log` 分别指向请求、结果和 UE 日志。对照的 `preview` 指向 2560×800 的 `comparison.png`，另有差异图 `difference`、整帧 RGB 差异统计 `metrics` 和两次渲染记录 `renders`。这些数值衡量像素变化，无法评价表情质量。

同一事件循环内的调用会排队。单次 UE 进程超时为 600 秒，对照会依次启动两次。请给外层调用预留排队时间。引擎失败或截图校验失败时函数抛出异常，可根据异常中的运行目录查看 `result.json` 和日志。

在仓库根目录运行 `python -m unittest discover -s tests -p test_preview.py -v` 可执行[五项单元测试](../tests/test_preview.py)。测试替代 UE 进程，其余路径校验、PNG 校验和像素对照使用底层实现。

实机验证使用角色 02 的项目工程独立副本，在 UE 5.8 下以 `compare` 渲染 Joy 加 A 元音。两张单图与并排图均通过检查。MToon 日志读回 `Joy=0.4`、`Viseme_A=1`，眉毛和左右眼睑各补足 0.6。
