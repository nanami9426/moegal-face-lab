"""Collect one or more Contact QA runs. No GLB or graphics context required."""
import argparse, json
from pathlib import Path

def row(folder):
    m=json.loads((folder/'contact.json').read_bytes())
    # Deduplicate the baseline and shared endpoints of the individual sweeps.
    poses={}
    for r in m['states']:
        poses.setdefault(tuple(sorted(r['weights'].items())),r)
    assert len(poses)==m['distinct_poses']
    metrics=[r['geometry'] for r in poses.values()]
    samples=[v for r in poses.values() for v in r['views'].values()]
    full=next(r for r in m['states'] if r['label']=='JawTongue' and r['t']==1)
    mgs=[v['tooth_min_occlusion_mm'] for v in samples if v['tooth_min_occlusion_mm'] is not None]
    def view(k):return [full['views'][str(a)][k] for a in m['angles_deg']]
    return dict(name=folder.name,sha256=m['glb_sha256'],resolution=m['resolution'],steps=m['steps'],
        angles=m['angles_deg'],poses=len(poses),projected=len(samples),
        detached=sum(g['free_of_wall'] for g in metrics),
        touching_floor=sum(g['lower_wall']['min_mm']<m['lip_width_mm']*1e-5 for g in metrics),
        valid_views=sum(v['central_dark_suspicion'] is not None for v in samples),
        dark_views=sum(bool(v['central_dark_suspicion']) for v in samples),
        tooth_overlap_poses=sum(g['teeth']['crossing_pairs']>0 for g in metrics),
        tooth_samples=sum(v['tooth_cross_samples'] for v in samples),
        tooth_edge_samples=sum(v['tooth_tongue_edge_samples'] for v in samples),
        tooth_min_occlusion_mm=min(mgs,default=None),
        full_floor_mm=full['geometry']['lower_wall']['min_mm'],
        full_floor_crossings=full['geometry']['lower_wall']['crossing_pairs'],
        full_nearest_tooth_mm=full['geometry']['teeth']['min_mm'],
        full_dark_frac=view('dark_gap_cols_frac'),full_center_mm=view('midline_gap_mm'),
        full_area_mm2=view('tongue_mm2'),full_depth_step_mm=view('depth_step_med_mm'))

def number(x,percent=False):
    if x is None:return '—'
    return f'{x:.1%}' if percent else f'{x:.3f}'
def vector(xs,percent=False):return ' / '.join(number(x,percent) for x in xs)
def md(all_runs):
    r=all_runs[0]
    assert all((j['angles'],j['steps'],j['resolution'])==(r['angles'],r['steps'],r['resolution']) for j in all_runs)
    lines=['# 舌体接触复核','',
        f"每条动作从 0 到 1 取 {r['steps']+1} 档。每个独立姿态以 {r['resolution']} 像素方图正交投影，机位顺序为 "+' / '.join(f'{x}°' for x in r['angles'])+'。表中长度单位为毫米。','',
        '## 满张口并抬舌','',
        '| 版本 | 离下壁最近 | 与下壁相交的面片对 | 与牙最近 | 中央间隙高度中位数 | 全宽暗带列占比 |',
        '| --- | ---: | ---: | ---: | --- | --- |']
    for j in all_runs:
        lines.append(f"| {j['name']} | {number(j['full_floor_mm'])} | {j['full_floor_crossings']} | {number(j['full_nearest_tooth_mm'])} | {vector(j['full_center_mm'])} | {vector(j['full_dark_frac'],True)} |")
    lines += ['','## 全部动作去重后','',
        '| 版本 | 脱离腔壁 / 姿态数 | 中央暗带 / 可测视图 | 全部视图 | 牙舌相交姿态 | 牙舌交点可见交界 / 投影样本 | 交点最小遮挡深度 |',
        '| --- | ---: | ---: | ---: | ---: | ---: | ---: |']
    for j in all_runs:
        lines.append(f"| {j['name']} | {j['detached']} / {j['poses']} | {j['dark_views']} / {j['valid_views']} | {j['projected']} | {j['tooth_overlap_poses']} | {j['tooth_edge_samples']} / {j['tooth_samples']} | {number(j['tooth_min_occlusion_mm'])} |")
    lines+=['','可测视图需要至少五个有效中央列。舌体被遮住时不判通过。相交表示表面交叠，不表示拓扑已焊接。交点遮挡深度是交点与该像素最近可见面的深度差，正值表示交点在可见面后方。','',
        '## 数据指纹','']
    for j in all_runs:lines.append(f"- {j['name']}  \x60{j['sha256']}\x60")
    return '\n'.join(lines)+'\n'

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('runs',type=Path,nargs='+')
    p.add_argument('--out',type=Path,required=True)
    a=p.parse_args()
    a.out.mkdir(parents=True,exist_ok=True)
    runs=[row(x) for x in a.runs]
    (a.out/'comparison.md').write_text(md(runs),encoding='utf8')
    (a.out/'comparison.json').write_text(json.dumps(runs,indent=2),encoding='utf8')
