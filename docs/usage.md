# 新角色与任务管理

## 登记输入

[角色配置](../config/characters.json)在服务启动时读取。示例配置的输入仍在原工作区的 inputs 下。路径相对于配置文件所在目录，`UE_ROOT` 和 `BLENDER_EXE` 可覆盖工具路径。

用下面的命令创建一份不入 Git 的本机配置。仅第一次复制，已有文件请直接编辑。

~~~powershell
if (!(Test-Path config/local.json)) {
    Copy-Item config/characters.json config/local.json
}
~~~

在 `characters` 内新增一项，保留其他字段。用真实路径替换下面的示例。没有清晰正面原画时省略 `front`。`chin` 取 0 至 1，建议先用 0。

~~~json
"hero": {
  "name": "新角色",
  "input": "D:/Characters/Hero.glb",
  "front": "D:/Characters/Front.png",
  "chin": 0
}
~~~

~~~powershell
$env:FACELAB_CONFIG = (Resolve-Path config/local.json).Path
.\facelab.cmd list
.\facelab.cmd build hero --target partition
.\facelab.cmd mcp-config
~~~

也可以每条命令在子命令前加 `--config config/local.json`。移动仓库后须重新生成 MCP 配置并更新客户端，重新启动服务。原来生成的 MCP 配置显式绑定其配置文件，修改环境变量不会影响已启动的服务。

## 选择路线

- 默认 `full` 以形态键构建 GLB、FBX 和 UE 工程，运行 52 帧 UE 检查，再生成可编辑 Blender 工程和几何复验。`--target ue` 到 UE 即止。`--no-qa` 仅关闭 UE 运行检查，不能用来通过基线回归。
- 只做通用模型用 `--target glb`。只要可编辑工程用 `--target blend`。留意 `--target texture` 的中间贴图不是形态键成品。
- 选 `--driver material` 走 UE 动态材质路线，表情依赖游戏端着色器，GLB 不包含 38 个面部键。该路线不提供独立形态键、口腔和形变检查模块。
- `--strength` 是眼周法线修正强度，范围大于 0 且不超过 1。`--chin` 覆盖当前角色的下巴修正。变更输入、驱动、强度、下巴或 UE 检查选项要新建任务。

## 从小步骤开始

~~~powershell
$task = .\facelab.cmd build char02 --target preflight | ConvertFrom-Json
$id = $task.job_id
.\facelab.cmd step $id partition --single
.\facelab.cmd step $id texture --single
.\facelab.cmd step $id glb
.\facelab.cmd step $id full --background
.\facelab.cmd status $id --wait 20
~~~

`--single` 只执行目标模块，若前置未满足直接提示。默认模式会补齐缺少的模块。任务进行中重复调用 status 即可，重新执行 build 会创建另一份任务。遗失任务 ID 时，从 list 的 recent 查最近六条。完整索引可按配置里的 runs 查找。

## 找成品和检查记录

作业根是 `runs/<job_id>`。状态中的 `summary` 给出本机绝对路径，`artifacts` 给出各模块主要产物，summary.json 的 files 和 digests 保留文件清单和指纹。`request.json` 存冻结输入，日志放在 `logs/`，导出器细节见 `export/logs/`。用下列命令打开 MToon 工程。

~~~powershell
$r = .\facelab.cmd status $id | ConvertFrom-Json
$app = Split-Path $r.artifacts.ue
& "$app/Play-MToon.cmd"
~~~

| 状态 | 建议操作 |
|---|---|
| new | 已创建目录。检查提交时的环境提示，按需继续。 |
| queued / running | 等待后查询，避免重复提交。 |
| ok | 当前目标完成。 |
| review | 当前目标完成。检查 review 指出的图片和部位，再决定是否继续。 |
| failed | 先看 log、error 和 next。失败目录留作诊断，修复后新建作业。 |

同一任务由 .busy 保护。Windows 上查询 running 作业时会检查工作进程。确认已退出会返回 failed，保留磁盘上的最后一份记录和锁。如果刚排队就被中止，或进程状态不可查，仍需手动确认后台进程是否在工作。保留旧目录，使用新 ID 重跑。没有自动清理源文件或覆盖旧作业的动作。

## 常见受阻点

预检通过只说明基础结构可读。分区另需单节点、内嵌纹理、原始 UV、正确朝向及已应用的变换。若双眼在原画中闭合、倾斜或严重遮挡，可以在新配置中去掉 front 比对。若袖口连到身体或腿和裙摆无法区分，骨架拟合会报错。此时仍可独立使用面部分区和贴图。运行 UE 时保留导入法线及两套 UV，详见[动作面板](../engine/ue/Template/MorphControls.md)。
