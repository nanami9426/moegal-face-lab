# 双角色回归检查

用同一角色的完整 UE 作业与基线已交付结果对照。比较过程仅读取已有作业和证据包，无需启动 Blender 或 Unreal。运行环境需要 Python 3.11 以上、NumPy 和 Pillow。

## 使用

从仓库根目录执行 `.\facelab.cmd regress` 可重建两个角色并比较。只检查现有任务时用 `.\facelab.cmd compare <任务ID>`。通过时 `passed` 为 true。完整报告保存在任务目录的 `regression.json`。

默认包含 13 项检查。需要复验连续动作及口腔时，把已完成形态键任务的标识填入下面的 `$id`。已经完成的模块不会重复生成。两项完成后比较器会检查全部 15 项。

~~~powershell
$id = '替换为已有任务标识'
.\facelab.cmd step $id motion --single
.\facelab.cmd step $id contact --single
.\facelab.cmd compare $id
~~~

单独调用底层比较器时，将路径换成包含 summary.json 的作业目录，基线使用 `../FaceLabData/Baseline.zip`，无需解压。省略 --out 时 JSON 输出到终端。

~~~powershell
.\.venv\Scripts\python.exe -B -X utf8 -m facelab.regression --character char01 --run ./runs/char01 --evidence ../FaceLabData/Baseline.zip --out ./reports/char01.json
.\.venv\Scripts\python.exe -B -X utf8 -m facelab.regression --character char02 --run ./runs/char02 --evidence ../FaceLabData/Baseline.zip --out ./reports/char02.json
~~~

退出码 0 表示所有检查通过，1 表示有差异或作业不完整。程序调用示例如下。

~~~python
from pathlib import Path
from facelab.regression import compare

report = compare("char01", Path("runs/char01"), Path("../FaceLabData/Baseline.zip"))
for check in report["checks"]:
    if not check["passed"]:
        print(check["name"], check["detail"])
~~~

## 角色基线

[fixtures/baseline.json](../fixtures/baseline.json) 只保存指纹、计数、名称和复核清单。模型来自基线交付 GLB，同时与原始构建作业、发布校验清单及证据包记录交叉核对。两套 52 张截图与原始作业逐张核对过字节。基线包含原证据包的 SHA-256，重新打包会触发证据包检查失败。

| 样例 | 原始输入 | 正面参考 | 下巴强度 | 身体三角形 | 面部三角形 | 总三角形 |
| --- | --- | --- | ---: | ---: | ---: | ---: |
| char01 | 20261223154356_7d2bd35d.glb | 无 | 0 | 207997 | 51741 | 259738 |
| char02 | 20261223194627_ef239228.glb | 有 | 1 | 207997 | 59759 | 267756 |

两份基线均以 morph 驱动完成 UE 构建和预览，状态为 review。通过表示复现了已记录的结果。两名角色各有七项待人工复核的问题，例如刘海遮挡眉毛和斜视角的眼睑。新增或消失的项目都会报告，顺序变化不影响结果。具体见 review.added、review.removed 及 review.current。

## 基线来源与界面改名

对原始成品和中性 GLB 的 JSON 块只更新 asset.generator，重新计算填充和长度，保留全部二进制数据。构建前已固定新指纹。source_sha256 和 source_neutral_sha256 对应原文件，sha256 和 neutral_sha256 是执行比较时使用的指纹。

两张面板截图左上角的标题改为 AOI。原始证据包保持不动。只有 Custom_Panel 和 MToon_Panel 在比较前会在**参考图**上应用同一张[固定标题](../fixtures/panel-title.png)。以左上为原点，位置 (101, 55)，宽 53、高 28。图块取自角色 01 首次改名后的 Custom 控制面板，比较器中固定了 SHA-256。两名角色共用这张图块，实测图全幅参与计算。报告保留替换前的 raw_mae 和参考区域 reference_title_xywh。标题被意外覆盖同样会报错。

## 核对内容

- 联合读取 summary.json、ready/preflight.json 和 ready/Source.glb，对照原始模型、预处理结果、正面参考指纹、下巴参数、法线修补数与作业状态。
- 直接检查 export/game/Aoi.glb、export/neutral/Aoi.glb 和各阶段来源记录。最终 GLB 采用严格字节指纹，改动文件元数据也会触发失败。独立核对 23 个关节与逆绑定、两个材质的网格与 UV、实际关节索引和权重、38 个形态键名称与变形数据。JSON 中 model 包含实测值。
- 通过 export/ue/ue.json 和本次 FBX 哈希核对导出记录。FBX 可能含时间信息，跨作业不要求字节相同。通过 export/logs/morphs.json 核对 UE 导入的键名、材质槽和法线设置。检查 export/run.json、summary.json 及 export/logs/preview.log 中的运行状态与 15 个常规、5 个手动、18 个修正通道绑定记录。
- 比较 export/AoiLab/Saved/Proof 中的截图和压缩包 Reports/Character01/UE 或 Reports/Character02/UE 下的同名文件。Custom、MToon 各 26 张，缺失、多出、损坏或尺寸变化均失败。逐张处理，避免平均后抵消孤立错误。

- 运行 motion 后，逐项对比 240 帧的动作指令和形态键权重。这里核对动作数值，截图指标仍只覆盖上面的固定机位。
- 运行 contact 后，检查口腔报告来自本次模型和形态记录，并与封存的 91 个姿势检查结果比对。

## 像素容差

比较 1600×1000 PNG 的 8 位 RGB，不对齐、不缩放，不使用透明度。每帧均需满足下表。相同字节可直接确定差值为零。差异帧的 screenshots.frames 记录指标与 exceeded，screenshots.failed 列出文件名。

| 指标 | 通过条件 | 用途 |
| --- | --- | --- |
| mae | 全图各通道平均绝对误差 ≤ 1.5 | 容忍轻微量化，发现全局色偏 |
| changed_fraction | 任一通道绝对差超过 24 的像素占比 ≤ 0.5% | 发现轮廓错位或大面积变化 |
| tile_mae | 所有不重叠 50×50 图块中的最大平均绝对误差 ≤ 12 | 发现只影响眼睛、牙齿等局部的小范围错误 |

这是固定机位下的工程容差。切换 GPU、光照、引擎或抗锯齿设置可能产生差异。先检查失败帧及渲染环境，避免直接放宽容差掩盖问题。未采样的动作或视角仍需单独检查。

## 自测

~~~powershell
.\.venv\Scripts\python.exe -B -X utf8 -m unittest discover -s tests -p test_regression.py -v
~~~

[测试用例](../tests/test_regression.py) 覆盖基线数量、轻微亮度波动、局部异常、尺寸改变、缺失或损坏截图，以及作业记录不全时的独立失败诊断。测试使用合成像素，无需模型或证据包。

## 导出离线对照页

[对照页工具](../facelab/gallery.py)会重新比较两个任务。依次填写长直发和双丸子头的任务 ID，以下命令使用本机[工作记录](worklog.md)里的样例。新文件名必须以 .html 结尾。指定文件已存在时会停止，避免覆盖。

~~~powershell
.\.venv\Scripts\python.exe -B -X utf8 -m facelab.gallery 6a388a3f612d4d6a 7e62d488f3a24fbb --out ./reports/Comparison.html
~~~

打开输出文件，切换微笑说话与眨眼、正面、闭眼、侧脸、仰视和自定义材质。检查明细可展开。HTML 内嵌原始 PNG，离线可看，包含角色画面，按个人资产保管。页面仅精选 12 组对照，数值仍按全部 104 张实测图计算。
