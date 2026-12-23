# FaceLab

从一份直立二次元角色 GLB 构建可编辑的 Blender 模型、带形态键的 GLB 和 FBX，以及可直接预览的 UE 5.8 工程。默认启用真实口腔、眼周法线修正和分区表情混合。也可以选动态材质路线。

[操作手册](docs/README.md) · [模块表](docs/modules.md) · [Agent 调用](docs/mcp.md) · [回归结果](docs/worklog.md) · [维护规则](AGENTS.md)

## 本机直接运行

在仓库根目录打开 PowerShell。当前工作区已经安装好独立环境，以下第一行查看登记角色，第二行完整构建角色 02。

~~~powershell
.\facelab.cmd list
.\facelab.cmd build char02
~~~

默认前台等待，最后一条命令返回 JSON。查看 `artifacts` 下的 `glb`、`blend`、`fbx` 和 `ue`。启动游戏预览时运行工程目录中的 `Play-MToon.cmd`。每次构建使用新的目录，基线文件保持只读。`review` 表示运行完成但有美术提示，`failed` 才是失败。

只想先判断眼睛识别得好不好，可以这样接着做。

~~~powershell
$job = .\facelab.cmd build char01 --target partition | ConvertFrom-Json
$job.artifacts.partition
.\facelab.cmd step $job.job_id full
.\facelab.cmd preview $job.job_id smile_talk
.\facelab.cmd compare $job.job_id
~~~

[Build-Both.cmd](Build-Both.cmd) 可双击，串行构建两个示例并和基线比对。命令行对应 `.\facelab.cmd regress`。需要保留 Baseline.zip。仅制作新角色不依赖该基线。

## 新克隆与换机

1. 按[安装说明](docs/install.md)准备 Windows x64、uv、Python 3.13、Node.js、Blender 5.2 和 UE 5.8。首次恢复外部运行时需保留 Runtime.zip。只跑面部分区时不调用 Blender 和 UE。
2. 在仓库根执行 `.\setup.cmd`。脚本建立环境、安装依赖、恢复并核对外部文件，生成本机 `MCP.local.json`。移动目录后需重新生成本机配置。勿复制旧虚拟环境。
3. 按[配置说明](docs/usage.md)设置输入和工作目录。示例文件保存在原工作区，Git 中没有用户模型。
4. 将 `MCP.local.json` 的 `mcpServers.facelab` 合入支持 stdio 的客户端配置。没有改动系统全局注册。启动后先调用 `face_catalog`，制作角色只需 `face_build(character="char01")`。

## 适用边界

已验证两个原始高模。读取器要求单节点、单网格、单三角图元、内嵌底色纹理、应用变换和无骨骼的 GLB。身体算法依赖双臂放低分开、可区分的腿和裙摆。其他来源的 GLB 请先跑预检及分区。手部仍为整掌绑定，没有独立指骨、自动音频转口型、衣发物理或多级 LOD。UE 结果为本地 Development 工程，未做 Shipping 验证。

本仓库保留处理算法、第三方许可文件和恢复清单。第三方运行时与个人资产的使用范围见[安装和依赖说明](docs/install.md)。
