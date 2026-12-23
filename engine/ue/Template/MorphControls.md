# 形态键预览与混合

角色的骨骼网格含 `Blink_R` 时，组件自动启用形态键。原有 15 项运行时自动控制与 5 项手动预览分别绑定，材质版继续使用动态材质参数。按 H 显示控制面板，左侧会列出该网格支持的预览键。

## 在项目中比较

建议先按 1 回到中性，按 B 暂停自动眨眼，再按住下列键。松键会平滑复位。按 2 切换微笑，按 A 检查说话时的嘴角变化，按 C 检查双眼闭合。按 6 可单独检查右眼眨眼。

| 按住 | 形态键 | 单帧 `-AoiPose` 追加参数 |
| --- | --- | --- |
| 7 | HappyEyes 笑眼 | `-AoiHappyEyes=1` |
| 8 | JawOpen 张口 | `-AoiJawOpen=1` |
| 9 | TongueUp 抬舌，同时张口 | `-AoiTongueUp=1` |
| Z | IrisSmall 缩小虹膜 | `-AoiIrisScale=-1` |
| X | IrisLarge 放大虹膜 | `-AoiIrisScale=1` |

蓝图函数 `SetMorphPreview(HappyEyes, JawOpen, TongueUp, IrisScale)` 的前三项范围为 0 至 1，最后一项为 −1 至 1。示例角色的游戏输入每帧更新该函数，自定义蓝图接管时应关闭示例角色对应的键盘输入。缺失的附加形态键自动跳过。

## 分区混合

表情组件绑定 15 个自动键与 5 个手动键。检测到 18 个完整的校正键后，蓝图只读属性 `bRegionalMix` 开启。日志会出现 `AOI_MORPH enabled=1 matched=15 total=38`、`AOI_MANUAL matched=5` 和 `AOI_CORRECTIVES enabled=1 matched=18`。截图日志 `AOI_MORPH_SHOT` 记录实际读回的非零权重。

Joy、Angry、Sad、Surprise 各增加四个同名前缀的区域键，如 `JoyBrow`、`JoyLid_R`、`JoyLid_L`、`JoyMouth`。每个表情保留原整脸键承担的共同部分，额外区域键只补差值。检查眉毛总量时要把 `Joy` 和 `JoyBrow` 相加，其他区域同理。

- 五个元音的平滑权重之和限制在 0 到 1，记作 V。说话时眉毛保持完整表情。微笑嘴角保留 `1 − 0.60 × V`，其他表情嘴角保留 `1 − 0.88 × V`。口型和抬舌控制量随发音强度淡出，嘴角再按实际张口量衰减。
- 左右眼分别扣除各自的眨眼量和实际笑眼量。笑眼会随闭合较多的那只眼淡出，可与手动张口同时使用。双眼闭合不会减弱嘴型，单眨时另一侧眼睑的表情继续保留。
- `BlinkMid_R` 与 `BlinkMid_L` 的附加权重各为 `4 × b × (1 − b)`，其中 b 为该侧常规眨眼闭合量。全开与全闭时为零，半闭时为 1。

## 整脸混合

缺少任一校正键时，组件使用整脸混合，日志为 `AOI_CORRECTIVES enabled=0`。

- Joy、Angry、Sad、Surprise 为整脸预设。当前网格把眉眼和嘴角存放在同一个形态键内，因此说话和双眼闭合时会整体减弱。满强度发音保留 20% 的预设。双眼完全闭合保留 4%。两项同时为满强度时保留 0.8%。
- 预设强度乘以 `(0.20 + 0.80 × (1 − V)) × (1 − 0.96 × min(R, L))`。V 是五种元音的实际平滑权重和，限制在 0 到 1。R、L 是包含自动眨眼、额外闭眼和单眨后的左右闭合量。单眼眨眼不会单独触发双眼衰减。Wink 的右眼闭合量独立，伴随的 0.35 倍 Joy 遵循上述规则。
- 张口与笑眼互斥，张口优先。抬舌自动联动至少相同强度的张口。发音优先于手动口腔预览，普通眨眼与单眨优先于笑眼。笑眼、张口手动预览时，预设再乘 `(1 − 实际笑眼量) × (1 − 实际张口量)`，减少叠加变形。Z 和 X 同时按下时虹膜恢复原大小。
- 日志中 `AOI_MORPH enabled=1 matched=15 total=20` 与 `AOI_MANUAL matched=5` 表示完整绑定。自动控制数量独立于附加键。截图时 `AOI_MORPH_SHOT` 记录当前非零值。模型只包含部分附加键时，第二项和总数按实际情况变化。

## 逐帧对照

比较两个工程时，请使用相同的运行时和各自的网格。在工程根目录使用 PowerShell 执行下列命令，替换为本机引擎路径。建议保留原始 `Saved/MixClip` 备份，重复运行前换用干净的输出目录。

```powershell
$project = (Resolve-Path .\AoiLab.uproject).Path
& 'D:\UE_5.8\Engine\Binaries\Win64\UnrealEditor-Cmd.exe' $project -game -windowed -ResX=1280 -ResY=800 -ForceRes -d3d11 -NoVSync -NoScreenMessages -unattended -nop4 -nosound -nosplash -noanalytics -NoLiveCoding -NoCrashDialog -NoSourceControl -ddc=InstalledNoZenLocalFallback -AoiMixClip "-abslog=$PWD\Saved\MixClip.log"
```

该模式强制使用 MToon、0° 灯光和 FXAA，关闭自动眨眼、视线跟随和面板。每次只推进 1/30 秒，等待骨骼与相机更新后请求截图，再推进下一帧。输出 `Saved/MixClip/0000.png` 到 `0239.png`。每帧日志 `AOI_MIX_FRAME` 给出输入，`AOI_MORPH_SHOT Mix####` 为权重读回。`-AoiQA`、`-AoiClip` 和 `-AoiPose` 可分别运行。

| 帧号 | 镜头与动作 |
| --- | --- |
| 0000–0059 | 正面张口、抬舌、落舌、闭口 |
| 0060–0119 | 正面微笑，依次发 A、I、U、E、O，0090 双眼闭合 |
| 0120–0179 | 水平转到 48° 重复发音和双眨，0150 双眼闭合 |
| 0180–0239 | 正面微笑，0192 和 0208 双眼半闭，0198–0202 全闭，0221 和 0229 右眼半闭，0224–0226 右眼单闭 |

## 验证记录

UE 5.8.4 的 AoiLabEditor Win64 Development 目标已通过编译，BuildId 为 55116800。可从项目根目录运行 `MCP\tests\check_morph.cmd` 复验 MSVC 单元测试，按需设置环境变量 `VCVARS` 指向本机 `vcvars64.bat`，`AOI_TEST_CACHE` 指向测试缓存目录。两条混合分支各覆盖 26,620 组语音及眨眼组合，另检查 240 帧时序、独立单眨、五个附加预览键、元音叠加和复位。测试验证权重计算，实际模型的口腔和眼睑接触仍需检查 UE 画面。

## 近景取景

使用 -AoiPose -AoiToon=1 -AoiFollow=0 -AoiYaw=90 -AoiSpan=23 检查正侧面。反方向使用 -AoiYaw=-90。单帧相机取景范围为 14 至 160，默认值为 34。
