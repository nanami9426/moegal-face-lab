# 角色处理引擎

这里存放可单独调用的模型处理程序和 UE 工程模板。日常使用请从[项目入口](../README.md)运行。按需查阅[模块与产物](../docs/modules.md)、[依赖恢复](../docs/install.md)和[回归检查](../docs/regression.md)。

## 数据流

- `preflight.py` 检查输入并在副本修复确定可修复的零法线。
- `partition/` 拍摄正面、定位 28 个五官点、结合深度和连通性分区并生成贴图坐标。
- `texture/` 从角色自身取色并绘制矢量图层。正面参考图可选，仅用于校准眼型。
- `rig/` 拟合骨架及蒙皮，保留脸部，简化身体。`drive/` 生成眼部参数及动态材质输入。`frame.py` 计算 UE 相机和眼位。
- `chin.py` 可选修整下巴。`ue/Template/MCP/mesh/fix.py` 修正眼周法线。
- `shapes.py` 生成形态键，调用 `lid_detail.py` 与 `oral.py` 建立眼睑和口腔。输入须为带 AutoFace、两套 UV、头部权重和对应图层的中性模型。
- `ue/pipeline.py` 执行法线、模型、FBX 和 UE 导出，支持从已验证的上一阶段接续。`editable/` 生成可编辑工程并重读。
- `verify_mix.py`、`qa/`、`profile/`、`contact/` 分别覆盖表情混合、几何检查、口周侧脸和口腔接触。

## 直接调用

各脚本的参数和工作目录各有约定。优先从[调度表](../facelab/stages.py)提取实际命令，避免手工猜测坐标、骨骼名或文件路径。单角色底层 `run.py` 和 `server.py` 保留专用输入接口，默认驱动为动态材质。项目根目录的 `facelab.cmd` 与统一 MCP 默认选用形态键。
