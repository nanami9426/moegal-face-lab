# 模块与产物

命令行的 `build --target`、`step` 和 MCP 的 `face_step` 共享[依赖表](../facelab/stages.py)与[执行器](../facelab/jobs.py)。每个阶段可以单独指定。新作业按依赖计算，已完成的同一任务可以只跑某一项。

| 名称 | 直接输入 | 主要产物或验证点 |
|---|---|---|
| preflight | 注册的原 GLB | ready/Source.glb、preflight.json，记录原始指纹和修复项 |
| partition | preflight | partition/regions.png、keypoints.png、左右侧视回放 |
| texture | partition，可选正面图 | texture/Face.svg、Face.png、layers、双材质 Aoi.glb |
| fit | preflight 和原 GLB | rig/skin/skeleton.json、skin.npz。可跳过贴图单独拟合骨架 |
| rig | texture、fit | rig/Aoi.glb。身体约 20.8 万三角面，脸另计 |
| drive | texture | drive/ueinputs/eyes.json、portrait.ini、材质代码和图集 |
| chin | rig，强度须大于零 | chin/Aoi.glb、qa.json |
| normals | rig、drive，若启用则加 chin | 形态键路线写 export/neutral，材质路线写 export/game |
| glb | normals | export/game/Aoi.glb。形态键路线附 shapes.json 和 AutoFace.png |
| fbx | glb | export/ue/Aoi.fbx、ue.json，重新读回材质与形变 |
| ue | fbx | export/AoiLab/AoiLab.uproject。开启验证后在 Saved/Proof 保存 52 张截图 |
| blend | glb，形态键路线 | editable/Editable.blend 与逐键重读报告 |
| verify | glb，形态键路线 | qa 下的几何、正面连续眨眼和口周侧面报告 |
| contact | glb，形态键路线 | contact/contact.json 与 CSV，91 个去重姿势，三种视角 |
| motion | ue，形态键路线 | motion/trace.json 与工程 Saved/MixClip 下 240 帧 MToon 动作 |
| full | 组合目标 | 完成 ue，形态键路线另做 blend 和 verify。耗时较长的 contact 和 motion 可按需追加 |

## 复用中间文件

要独立执行某个模块，先查看 `status` 的 `ready` 列表，执行 `.\facelab.cmd step <任务ID> <模块> --single`。要跳过前置步骤的管理、使用自己保存的兼容文件，可以直接运行底层脚本。下面从已完成的形态键任务中重建脸部及单独检查侧脸。

~~~powershell
$py = ".venv/Scripts/python.exe"
$state = .\facelab.cmd status $id | ConvertFrom-Json
$job = Split-Path $state.summary
$dst = "$job/rebuild-$([guid]::NewGuid().ToString('N'))"
& $py -B -X utf8 engine/shapes.py --input "$job/export/neutral/Aoi.glb" --texture "$job/texture" --out $dst
& $py -B -X utf8 engine/profile/profile_qa.py --neutral "$job/export/neutral/Aoi.glb" --after "$dst/Aoi.glb" --out "$dst/profile"
~~~

独立脚本不会自动登记到原作业。`engine/rig/fit.py` 可只用原 GLB 算权重，`engine/texture/run.py` 用 `--input`、`--partition`、`--out` 指定同次分区数据，`engine/drive/drive.py` 用 `--texture` 和 `--out`。不要跨角色拼接分区、眼位、参考图、蒙皮或贴图。

## 按问题选择复验

- 眼皮异常时看 texture 的五官图层和 verify 的 mixing.json，复查 eyes_half 与斜视。
- 侧脸有凹陷时看 verify 的 profile/profile.json，拍 profile 与反向 90°。法线控制受光，不能修正真实轮廓。
- 舌根和唇缘异常时追加 contact 和 motion。口底接触允许内部交叠，仍须观察可见部位。
- 换材质看 preview compare。对比两个几何驱动方案需要分别构建。
