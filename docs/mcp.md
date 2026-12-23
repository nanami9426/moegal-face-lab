# 统一 MCP 服务

FaceLab 在本机通过 stdio 与客户端通信。一个进程可选择多个登记角色。制作模型时返回任务 ID，预览和回归直接读取该 ID 对应的工程，无需再登记工程。实现见[工具声明](../facelab/server.py)和[通用接口](../facelab/api.py)。

## 安装

在仓库根运行 `.\setup.cmd`，已经安装好时可用 `.\facelab.cmd mcp-config` 单独生成配置。把根目录生成的 `MCP.local.json` 中 `mcpServers.facelab` 一项合入客户端的 MCP 配置，保留其他服务。不要把本机绝对路径文件提交到 Git。客户端启动命令等价于 `.\facelab.cmd serve`。终端单独启动后会等待协议消息。

## 可以直接交给 Agent 的指令

> 用 face_catalog 看登记角色。用户要成品就用 face_build，只填 character。记住 job_id。之后反复调用 face_status，wait 填 20。完成前不要再次 build。收到 review 时，列出复核项并用 face_image 查看相关画面。用户要 UE 预览就调用 face_preview。失败时报告日志位置和 next。只有用户明确要求比较基线时才调用 face_compare_baseline。

### 最短示例

下列每行是一条 MCP 工具调用，替换成上一步返回的 job_id。工具不接受任意命令或输入文件路径。

~~~text
face_catalog()
face_build(character="char02")
face_status(job_id="这里填任务标识", wait=20)
face_image(job_id="这里填任务标识", view="neck")
face_preview(job_id="这里填任务标识", preset="smile_talk")
face_compare_baseline(job_id="这里填任务标识")
~~~

想先看分区，就把第二步改成 `face_build(character="char01", target="partition")`。完成后取 `face_image(view="regions", job_id="这里填任务标识")`。确认分区合理后调用 `face_step(module="full", job_id="这里填任务标识")`。同一 ID 复用已有结果。

## 工具边界

| 工具 | 何时用 | 响应 |
|---|---|---|
| face_catalog | 初次接入或找回 ID | 登记角色、依赖、模块、预设和最近六个任务 |
| face_build | 新建一次制作 | 仅 character 必填。默认 full、morph、自动 UE 检查、角色自己的 chin |
| face_status | 作业执行中或需要找文件 | 状态、剩余步骤、主要产物、复核项及建议操作。最长等待 30 秒 |
| face_step | 继续同一模型 | module 取[阶段表](modules.md)的名称。single 为 true 时严格单步 |
| face_image | 读取已有图，不启动引擎 | regions、points、texture、neutral、blink、neck。后三个要求开启 UE 检查 |
| face_preview | 在已有 UE 工程拍新图 | front、profile、eyes_half、smile_talk、wink、compare。返回 PNG 路径和记录 |
| face_compare_baseline | 固定样例的客观回归 | 检查 passed，失败项目在 checks，完整逐帧数据见 report |

构建的 strength 是眼周法线修正量。预览 options 中的 weight 是情绪强度，strength 是发音强度。示例 `{"mood":"Joy","voice":"A","blink_r":0.5,"blink_l":0.5,"yaw":45,"span":23}`。更多参数见[预览说明](preview.md)。compare 预设比较同一角色两种着色，face_compare_baseline 比对封存样例。

## 自检

在仓库根运行。第一条启动真实客户端并构建分区。第二条还会分步接续到材质版 UE。第三条同时发起两项完整角色制作，包含模型对照和 UE 实拍，占用较多内存及显存。资源紧张时可先用 `.\facelab.cmd regress` 串行验证。

~~~powershell
$py = ".venv/Scripts/python.exe"
& $py -B -X utf8 tools/smoke.py
& $py -B -X utf8 tools/smoke.py --driver material --extend ue
& $py -B -X utf8 tools/smoke.py --both
~~~

已完成的任务可直接用 `tools/smoke.py --job <第一个ID> <第二个ID>` 通过客户端复验，不再重建。Windows 下启动 stdio 前加载 NumPy，避免首次调用比较器时阻塞。
