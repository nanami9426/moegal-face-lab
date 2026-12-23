# 七视角 MToon 对照

在 Windows 用 Blender 5.2.2 独立后台进程运行。脚本采用官方 [bpy-vrm-format 4.10.7](https://pypi.org/project/bpy-vrm-format/4.10.7/) 的 MToon 1.0 节点和 EEVEE。仅从 GLB 生成场景时需要此插件。先按[安装说明](../../../docs/install.md)恢复插件，在本脚本目录执行下列命令。也可将 `MTOON_PACKAGE` 指向已有 `io_scene_vrm` 的父目录。

```powershell
$blender = 'C:\Program Files\Blender Foundation\Blender 5.2\blender.exe'
& $blender -b --factory-startup --disable-autoexec --python-exit-code 1 -t 8 -P render.py -- INPUT.glb FRAME.json views --blend
```

对照不同模型时应使用同一份相机 JSON 和相同分辨率，分别写入不同目录。默认输出七张 1280×1280 PNG 和 `render.json`。重复运行会覆盖同名文件。`--quick` 只输出正面与右侧 45°，`--low-only` 只输出三个仰视角，`--size` 修改分辨率。`--blend` 另存带贴图、灯光和七台相机的 `MToon.blend`，再次打开无需插件。默认正面相机，材质预览采用场景灯光和世界，按 F12 渲染。

| 文件名 | 相机水平角 | 相机高度角 |
| --- | --- | --- |
| front、right、left、side | 0°、+45°、−45°、+75° | 0° |
| low_right、low_front、low_left | +24°、0°、−24° | −35° |

正水平角表示相机在 Blender +X 一侧。平视相机采用原正交画幅 `span` 和中心 `(center[0], -pivotZ, center[1])`。仰视相机向上看 35°，以平视画幅的 1.26 倍取景，中心沿 +Y 平移 0.12 个画幅、沿 −Z 平移 0.025 个画幅，让刘海、下颌和脖子同时入镜。仰视角用来检查下颌、颈部和刘海遮挡。

材质沿用各自的底色贴图和 UV。原始材质可用 UV0，面部材质可独立使用 UV1。使用固定的两盏白色太阳灯和 Standard 色彩变换，关闭投影，EEVEE 采样数为 16。相机、画幅、底图与 UV、输入摘要和光照摘要都在 `render.json`。

## 重新打开并验证

下例检查默认相机、七个正交视角、MToon 节点、内嵌底色和 UV。参考图是同一场景首次保存的渲染图，比较结果为 RGB 逐像素差异。新图路径应与参考图不同。省略 `--view` 时使用正面，`--reference` 与 `--report` 均可省略。

```powershell
& $blender -b --factory-startup --disable-autoexec --python-exit-code 1 views/MToon.blend -P check.py -- verify/rerender.png --view low_right --reference views/low_right.png --report verify/check.json
```
