# 角色骨架与游戏网格

作业中的 fit 和 rig 阶段分别运行 fit.py 和 game.py。单独使用 rig.py 可连续执行这两步。fit.py 使用直立、双臂分开的 A 姿势网格计算 23 根骨骼的关节、局部方向、逆绑定矩阵和蒙皮权重。game.py 将结果按同位置顶点映射至本角色的双材质网格，使用 meshoptimizer 简化身体，面部保留独立三角形并刚性跟随头部。管线内部文件名为 Aoi.glb。此处的网格位于眼周法线修正之前。

在 FaceLab 目录下，$out 指向完成 glb、fbx 或 ue 构建的目录。以下复核会在输出目录写入 audit.json、pose.json 和预览，需要 OpenGL 3.3。

```powershell
python -B engine/rig/compare.py "$out/texture/Aoi.glb" "$out/rig"
python -B engine/rig/pose.py "$out/export/game/Aoi.glb"
```

前者比较减面前后的轮廓，后者检查头、手臂等组合动作下的接缝和形变。这套 FK 骨架保留整体手掌，未拆出指骨。头发、裙摆与腋窝需做动作复核。
