# 从角色自己的面部图层构建 UE 驱动

本工具将面部图层转换成眼、眉、嘴的实时像素材质。它读取该次运行的轮廓、曲线、颜色和 PNG 图层。另需在 UE 工程中连接材质参数。此步骤不改动网格、法线、骨骼或动画。

## 运行

按[安装说明](../../docs/install.md)准备 Python 3.13 环境，在仓库根目录执行下列命令。将 `$texture` 改为包含 `Base.png`、`Skin.png`、`Face.png`、`parameters.json`、`layers/manifest.json` 及其 PNG 图层的中性导出目录。运行中不能更改输入文件。输出位置不能在该输入目录中，也不能已经存在 `ueinputs/` 或 `build.json`。

```powershell
$py = ".venv/Scripts/python.exe"
$texture = 'D:/Character/texture'
$partition = 'D:/Character/partition'
$run = 'D:/Character/driven'
& $py -B engine/drive/drive.py --texture $texture --out $run
& $py -B engine/drive/check.py --texture $texture --run $run --partition $partition
```

`check.py` 执行可选的离线验证。需要 Windows D3D11 和系统的 D3DCompiler_47，优先硬件，支持回退 WARP。省略 `--partition` 时跳过原模型投影的颜色比较。验证在 UV 画布上串联实际的两段 HLSL 并采样当前角色的两张纹理，未启动 Unreal Engine。脚本会生成 15 格 `sheet.png`，`validation.json` 记录全部 21 组控制值与验证结果。

## 输出与使用

| 文件 | 用途 |
| --- | --- |
| build.json | 输入、生成器、输出 SHA-256 和本次测得的嘴和眉眼参数 |
| ueinputs/T_Body.png | 从本次 Base.png 原样复制供 UV0 使用 |
| ueinputs/T_Skin.png | 供 UV1 使用的肤色及静态面部细节，不含眼、眉、嘴 |
| ueinputs/T_Eyes.png | 眼眉图集与眼睑曲线，需保留 RGBA8、原始尺寸、线性过滤及第 0 级采样，关闭 sRGB 和有损压缩 |
| ueinputs/eyes.json | 当前图集和采样位置。内部逻辑名 eyes.png 指 T_Eyes.png |
| ueinputs/eyes.hlsl、mouth.hlsl | 两段 UE Custom 节点代码，输出 Float3，需要使用同次构建的纹理 |

先将 `T_Skin` 的 sRGB 分量传给眼部节点，再把结果传给嘴部节点。两段代码使用 glTF TEXCOORD_1 的左上原点 UV 坐标，颜色为 0 到 1 的 sRGB 分量，传至线性端口前再统一转换。若皮肤纹理采样器已输出线性值，先将其转回 sRGB。避免在底图重复绘制眼睛、眉毛或嘴。

眼部输入为 `UV, Skin, Gaze, Blink, Brow, Tilt, Happy, EyeAtlas`。Gaze 为 XY，正数朝画面右、上。Blink 和 Brow 的 X 对应角色右侧、Y 对应角色左侧。Blink 范围 0 至 1，Brow 和 Tilt 范围 −1 至 1，Happy 范围 0 至 1。EyeAtlas 连接 T_Eyes 纹理对象。嘴部输入为 `UV, Skin, Jaw, Smile, AIU, E, O`，AIU 按 A、I、U 顺序输入三个浮点数。Smile 范围 −1 至 1，其余嘴部控制范围 0 至 1。控制量全零时为中性。

## 复查方法

- `iris_audit.py --before <原分区> --after <修正版分区> --out iris_audit.json` 比较两次虹膜圆拟合和颜色采样窗口。两个目录的眼部标签、面部投影与特征点文件必须相同。拟合时只让虹膜轮廓外侧的白色像素参与圆拟合，避免把虹膜内部的白色高光当作眼白。此诊断脚本只读已有检测结果。
- `compatibility.py --first <角色一运行目录> --second <角色二运行目录> --replay <角色二重跑目录> --reference <角色一原始六文件目录> --out compatibility.json` 比较各次构建的哈希。前两个目录需先运行 check.py，重跑目录需运行 drive.py。可附加 `--initial <同一角色调整前的运行目录>`，查看修订影响到的文件列表。

图集尺寸取决于角色的图层范围。请按 `build.json` 的 `atlas_px` 核对导入尺寸。修改图层后，应同步重建图集和代码。

`validation.json` 的 `neutral_vs_texture_roi_rgb` 衡量动态材质的中性姿态和静态贴图在眉眼嘴区域的 RGB 差异。该检查在二维画布上执行，实际三维场景的遮挡、光照和 UE 纹理导入效果需要在工程中复查。
