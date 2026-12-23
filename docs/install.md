# 在 Windows 上恢复 FaceLab 环境

从 Git 取到源码后，请另行保留运行时包 `Runtime.zip`。以下命令均在仓库根目录的 PowerShell 中执行。建议把仓库和运行目录放在较短的本地路径，给 UE 模板的长文件名留出空间。

## 1. 准备运行环境

| 运行范围 | 本机需要准备 |
| --- | --- |
| 仅恢复或检查文件 | Python 3.13，恢复脚本只使用标准库 |
| 人脸分区 | Windows 64 位、uv、下列 Python 环境和支持 OpenGL 3.3 的显卡驱动 |
| 生成贴图 | 在分区环境上增加 Blender 5.2，实测使用 5.2.2 LTS |
| 绑定及生成 GLB、FBX | 另需可从 PATH 调用的 Node.js，本机版本为 26.13.0 |
| UE 工程及运行时检查 | 另需 Unreal Engine 5.8.4 Win64。模板带预编译模块，换引擎构建版本可能需要重新编译 |

~~~powershell
uv venv --python 3.13 .venv
uv pip install --python .venv/Scripts/python.exe -r engine/requirements.txt
uv pip check --python .venv/Scripts/python.exe
~~~

[Python 依赖表](../engine/requirements.txt)固定版本，含 Windows 专用的 `pywin32`。原表中的 `Pillow` 和 `pillow` 均固定为 13.0.0，uv 会合并。首次安装需要能获取对应的 Python 和依赖包，或已有完整缓存。无需另跑 `npm install`。

## 2. 恢复被 Git 忽略的依赖

默认把运行时包放在与仓库同级的 `FaceLabData` 文件夹中，即从仓库根目录访问 `../FaceLabData/Runtime.zip`。也可以用 `--archive` 指定位置。原包的 SHA-256 为 `41762691d405c8a73ee29441b83ff1bf8fce86997896f845e11750ce078412fe`。

~~~powershell
$py = ".venv/Scripts/python.exe"
& $py tools/restore.py
& $py tools/restore.py --check
~~~

若使用其他位置，第一条恢复命令改为 `& $py tools/restore.py --archive 'D:\backup\Runtime.zip'`。

[恢复脚本](../tools/restore.py)按[逐文件清单](../tools/runtime.json)检查 328 个文件，共 305,250,373 字节。请使用可信仓库中的清单。脚本离线运行，首次恢复时先校验整包，再将缺失文件解压到临时目录，逐个核对 SHA-256，全部通过才补入 `engine/`。不会从压缩包覆盖源码。

- `--check` 只核验已安装文件，完整时返回 0，缺件或冲突时返回 1。显式加上 `--archive` 可在本地文件完整时同时核验原包。缺件时去掉 `--check` 执行恢复。
- 本地文件与清单不同会停止写入。检查提示的路径，先把需要保存的修改移到仓库之外，再重新执行。不要通过目录联接或符号链接重定向依赖目录。
- 安装完成后可以移走原包。重复执行会复查本地文件，全部完整时无需原包。仅有 Git 源码且缺少运行时文件时，需要找回相同的运行时包。

## 3. 核验环境

~~~powershell
& $py -B -X utf8 -m unittest discover -s tests -p test_restore.py -v
.\facelab.cmd list
node --version
~~~

测试使用临时小型 ZIP，验证缺件恢复、重复运行、冲突保护、校验失败与路径限制。上述检查不启动 Blender 或 UE。按实际安装位置配置当前 PowerShell 会话，直接使用 [引擎入口](../engine/run.py) 时也可分别传 `--blender`、`--engine`。

~~~powershell
$env:BLENDER_EXE = 'C:\Program Files\Blender Foundation\Blender 5.2\blender.exe'
$env:UE_ROOT = 'D:\UE_5.8'
Test-Path -LiteralPath $env:BLENDER_EXE
Test-Path -LiteralPath "$env:UE_ROOT\Engine\Binaries\Win64\UnrealEditor-Cmd.exe"
~~~

## 外部组件和许可位置

| 组件 | 本地记录 |
| --- | --- |
| YOLOv3、HRNetV2 两个 ONNX 模型 | [模型来源](../engine/partition/detector/README.md)、[权重清单](../engine/partition/detector/models/manifest.json)、[hysts 许可](../engine/partition/detector/models/LICENSE-hysts.txt)、[OpenMMLab 许可](../engine/partition/detector/models/LICENSE-OpenMMLab.txt) |
| meshoptimizer 1.3.0 | [Node 锁文件](../engine/rig/package-lock.json)，恢复后见 `engine/rig/node_modules/meshoptimizer/LICENSE.md` |
| Blender VRM 插件 4.10.7 | [版本及包哈希](../engine/texture/render/plugin.txt)，恢复后见 `engine/texture/render/package/bpy_vrm_format-4.10.7.dist-info/METADATA` 的 License 字段 |
| VRM4U | [许可文件](../engine/ue/VRM4U-LICENSE.txt)，插件主体恢复到 `engine/ue/VRM4U/` |
| UE 模板及 AoiFace 模块 | 二进制文件分别恢复到 `engine/ue/Template/Binaries/` 和 `engine/ue/Template/Plugins/AoiFace/Binaries/`。UE 编辑器需单独安装 |

Python 包的许可与项目信息可在 `.venv/Lib/site-packages/` 下对应的 `.dist-info` 目录查看。分发模型、插件或 UE 工程前，请逐项核对各自的授权范围。

## 从本地 Git 备份恢复

备份目录中有 `FaceLab.bundle`、`Runtime.zip` 和 `Baseline.zip`。后两份文件放在源码目录同级的 `FaceLabData` 中。在它的上一级目录执行下面的命令，目标目录须为空或尚未创建。

~~~powershell
git clone ./FaceLabData/FaceLab.bundle FaceLab
Set-Location FaceLab
.\setup.cmd
~~~

备份不包含输入角色、生成的大文件或本机客户端配置。按[角色登记说明](usage.md)修改输入和工作目录，再生成本机 MCP 配置。只有固定两个样例使用原件时才能复验已有基线。
