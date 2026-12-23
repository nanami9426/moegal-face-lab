# FaceLab Wiki

| 你想完成的事 | 从这里开始 | 主要代码 |
|---|---|---|
| 首次安装或校验丢失的文件 | [环境与依赖](install.md) | [恢复程序](../tools/restore.py) |
| 换角色、查状态、找到成品 | [使用指南](usage.md) | [配置](../facelab/config.py)、[命令行](../facelab/__main__.py) |
| 只处理一个模块或接着运行 | [模块与产物](modules.md) | [阶段表](../facelab/stages.py)、[作业执行器](../facelab/jobs.py) |
| 接入 Agent | [统一 MCP 服务](mcp.md) | [服务入口](../facelab/server.py)、[结果与提示](../facelab/api.py) |
| 拍表情和材质对照 | [UE 预览](preview.md) | [预览接口](../facelab/preview.py) |
| 操作 UE 键盘或蓝图 | [运行时混合规则](../engine/ue/Template/MorphControls.md) | [AoiFace](../engine/ue/Template/Plugins/AoiFace/Source) |
| 验证改动前后的差异 | [回归方法](regression.md) | [比较器](../facelab/regression.py)、[基线](../fixtures/baseline.json) |
| 并排检查两名角色的表情和侧脸 | [导出离线对照页](regression.md#导出离线对照页) | [导出工具](../facelab/gallery.py) |
| 查看这次工程化的实测结果 | [工作记录](worklog.md) | [测试目录](../tests) |

[返回项目首页](../README.md) · [项目维护要求](../AGENTS.md)
