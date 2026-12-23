# MToon 同机位近景

在 Windows、UE 5.8 Win64、Python 3.11+ 和 Pillow 下使用。从仓库根目录运行命令。将变量设为两个 AoiLab 工作副本的路径，保留各自的 Content 和 Config。两个工程均应使用支持 `-AoiSpan` 的相机模块。脚本会比对面部标定参数。

## 批量运行

```powershell
$baseline = 'work/baseline/AoiLab'
$candidate = 'work/candidate/AoiLab'
python -B engine/ue/capture.py --baseline $baseline --candidate $candidate --out work/stills --dry-run
python -B engine/ue/capture.py --baseline $baseline --candidate $candidate --out work/stills
```

可单独传 `--baseline` 或 `--candidate`，分别在新建子目录 `baseline/`、`candidate/` 中保存同名原始 PNG、命令、日志和哈希。目标子目录必须不存在。默认每图 1920×1200，`--width 2560 --height 1600` 可提高分辨率。`--span 23` 保持近景，数值越小裁切越紧。仅比较正脸和双侧面可加 `--only front profile opposite`。

| 文件 | 水平角 | 动作 |
| --- | ---: | --- |
| front.png | 0° | 中性 |
| profile.png | −90° | 正侧面，相机位于模型 +Y 一侧 |
| opposite.png | +90° | 另一侧正侧面，相机位于模型 −Y 一侧 |
| oblique.png | +45° | 斜侧 |
| half.png | 0° | 双眼闭合 50% |
| joy.png | 0° | Joy 100% |

以上均用 `-AoiPose -AoiToon=1 -AoiPitch=0 -AoiFollow=0 -AoiLight=0`，保持相同灯光与眼球方向。相机沿用 21° 视场角的透视投影。90° 描述相机相对模型坐标轴的朝向，不保证头模本身正好沿轴对称。

## 取景和验证

`-AoiPose` 支持水平角 −90° 至 90°，取景范围 14 至 160，默认取景 34。脚本会核验 `AOI_POSE_CAMERA`、MToon 和表情权重。内置 `-AoiQA` 的 MToon_Profile 使用 −86°、取景 37，其他检查图的取景通常为 32。比较两组近景时请使用同一组拍摄参数。

[静帧排版](boards.py) 接受 `--baseline` 和 `--candidate`，各传入两个角色的图片目录，按相同顺序排列。该布局针对 1920×1200 的截图。若使用 [表情视频](compare_video.py)，对应参数各传两个 `Saved/MixClip` 帧目录，`--traces` 依次提供角色一的基线、当前，以及角色二的基线、当前共四份追踪记录。视频和排版脚本均需指定 `--out` 输出目录。
