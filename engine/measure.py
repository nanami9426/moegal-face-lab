"""Read-only eye-shape review of the second character. Does not import fitting code."""
from pathlib import Path
import argparse,csv,json,hashlib
import cv2
import numpy as np
from PIL import Image,ImageDraw,ImageFont
from functools import lru_cache

HERE=Path(__file__).resolve().parent
# Broad search windows only. No eyelid, pupil, or mesh coordinates are supplied.
WINDOWS={'ref':(.398,.128,.602,.205),'raw':(.25,.29,.75,.60),'ue':(.27,.30,.73,.64)}
NAMES={'ref':'正面参考图','raw':'原始 GLB','ue':'基准 UE','new':'待测 UE'}
def rd(value):return round(float(value),5)

def anchors(image,kind):
    h,w=image.shape[:2]
    bounds=WINDOWS.get(kind,WINDOWS['ue'])
    x0,y0,x1,y1=np.rint(np.array(bounds)*[w,h,w,h]).astype(int)
    r,g,b=image[y0:y1,x0:x1].astype('i2').transpose(2,0,1)
    for delta,min_r,min_g in [(40,215,180),(38,196,169),(29,184,145)]:
        mask=(g-b>delta)&(r>min_r)&(g>min_g)
        n,_,stats,pts=cv2.connectedComponentsWithStats(mask.astype('u1'))
        ids=[j for j in range(1,n) if stats[j,4]>.00012*mask.size and
             .025*mask.shape[1]<stats[j,2]<.17*mask.shape[1]]
        pairs=[]
        for i in ids:
            for j in ids:
                dist=pts[j,0]-pts[i,0]
                if not .20*(x1-x0)<dist<.63*(x1-x0):continue
                if abs(pts[i,1]-pts[j,1])>.1*dist:continue
                if not .25<stats[i,4]/stats[j,4]<4:continue
                pairs.append((min(stats[i,4],stats[j,4]),i,j))
        if pairs:
            _,i,j=max(pairs)
            return np.rint(pts[[i,j]]+[x0,y0]).astype(int),[delta,min_r,min_g]
    raise ValueError(f'{kind}: no reliable pair of amber iris reflections; check camera, colour and neutral pose')

def eye(image,point,d,side,tol=13):
    x,y=point
    margin=int(.41*d)
    crop=image[y-margin:y+margin+1,x-margin:x+margin+1]
    if crop.shape[:2]!=(2*margin+1,2*margin+1):
        raise ValueError('Incomplete eye crop')
    r,g,b=crop.astype('i2').transpose(2,0,1)
    yg,xg=np.indices(g.shape)
    u=side*(xg-margin)/d
    v=(yg-margin)/d
    center=np.abs(u[0])<.042
    # Locate the upper inner lash trough along the iris axis. The lower rim
    # is where the yellow or dark pigment ends and skin begins.
    signal=g[:,center].mean(axis=1).astype('f4')
    smooth=cv2.GaussianBlur(signal[:,None],(1,0),.005*d).ravel()
    idx=np.flatnonzero((v[:,0]>-.300)&(v[:,0]<-.224))
    top=int(idx[smooth[idx].argmin()])
    paint=(g<155)|((g-b)>33)
    edge=np.where((v<.09)&(v>-.032)&paint,yg,-1).max(axis=0)[center]
    bottom=int(np.rint(np.median(edge)))
    height=bottom-top
    if not .19<height/d<.46:raise ValueError('Weak vertical aperture signal')
    white=(g>153)&(b>166)&(b-r>-tol)&(yg>top+1)&(yg<bottom-1)
    spans=[]
    for direction in [-1,1]:  # outer, inner
        gate=white&(direction*u>.125)&(direction*u<(.345 if direction<0 else .255))
        count,ids,stats,_=cv2.connectedComponentsWithStats(gate.astype('u1'))
        if count<2:raise ValueError('No detectable white margin on one iris side')
        best=1+np.argmax(stats[1:,4])
        if stats[best,cv2.CC_STAT_HEIGHT]<.23*height:raise ValueError('Weak visible sclera')
        selected=ids==best
        coords=direction*u[selected]
        max_dist=coords.max()
        tip=yg[selected][coords>=max_dist-.010]
        tip_y=np.median(tip)
        rows={}
        for yy in range(top,bottom+1):
            run=direction*u[yy,selected[yy]]
            if len(run):
                rows[yy]=(run.min(),run.max())
        spans.append((max_dist,tip_y,rows))
    outer,inner=spans
    width=(outer[0]+inner[0])*d
    middle=range(round(top+.43*height),round(top+.58*height)+1)
    widths=[(outer[2][yy][0]+inner[2][yy][0])*d-1 for yy in middle if yy in outer[2] and yy in inner[2]]
    if not widths:raise ValueError('Iris does not have bilateral white margins at mid-height')
    iris=np.median(widths)
    # Dark, approximately horizontal outline at the truncated base of the iris.
    rim=np.any((abs(yg-bottom)<.026*d)&(g<145),axis=0)
    lower_cover=np.mean(rim[np.abs(u[0])<.12])
    inside=[value[1] for yy,value in inner[2].items() if .57<(yy-top)/height<.71]
    # Interpretable proximity to the corner, not a fitted anatomical canthus.
    def tipxy(item,sign):
        return [rd(x+side*sign*item[0]*d),rd(y+item[1]-margin)]
    metrics=dict(width_D=rd(width/d),height_D=rd(height/d),aspect=rd(width/height),
          iris_D=rd(iris/d),iris_width_ratio=rd(iris/width),outer_reach_D=rd(outer[0]),inner_reach_D=rd(inner[0]),
          tilt_deg=rd(np.degrees(np.arctan2(outer[1]-inner[1],width))),
          inner_drop_D=rd(inner[0]-np.median(inside)) if inside else None,
          outer_corner_frac=rd((outer[1]-top)/height),inner_corner_frac=rd((inner[1]-top)/height),
          upper_D=rd((margin-top)/d),lower_D=rd((bottom-margin)/d),
          lower_ink_pct=rd(lower_cover*100))
    points=dict(amber_xy=[int(x),int(y)],upper_xy=[int(x),int(y+top-margin)],
                lower_xy=[int(x),int(y+bottom-margin)],outer_xy=tipxy(outer,-1),inner_xy=tipxy(inner,1))
    return metrics,points

def analyse(path,kind):
    if path.is_dir():path=path/'MToon_Neutral.png'
    img=np.asarray(Image.open(path).convert('RGB'))
    pts,thresholds=anchors(img,kind)
    dist=int(pts[1,0]-pts[0,0])
    records={};sensitivity={}
    for tol in [9,13,17]:
        try:
            sides=[eye(img,pt,dist,sign,tol) for sign,pt in zip([1,-1],pts)]
        except ValueError as e:
            if tol==13:raise
            sensitivity[str(tol)]={'error':str(e)}
            continue
        mean={}
        for key in sides[0][0]:
            vals=[m[key] for m,_ in sides]
            mean[key]=rd(np.mean(vals)) if None not in vals else None
        sensitivity[str(tol)]=mean
        if tol==13:
            records={k:dict(measurements=m,points=p) for k,(m,p) in zip(['character_right','character_left'],sides)}
    bounds=np.rint([pts[:,0].mean()-.985*dist,pts[:,1].mean()-.429*dist,
                    pts[:,0].mean()+.985*dist,pts[:,1].mean()+.160*dist]).astype(int)
    record=dict(source=path.name,sha256=hashlib.sha256(path.read_bytes()).hexdigest(),D=dist,thresholds=thresholds,
                mean=sensitivity['13'],eyes=records,white_tolerance_check=sensitivity,crop=bounds.tolist())
    return record,Image.fromarray(img).crop(bounds.tolist())


@lru_cache(None)
def font(size,bold=False):
    return ImageFont.truetype('C:/Windows/Fonts/msyh'+('bd' if bold else '')+'.ttc',size)

def board(rows,images,dest):
    ink='#392C31'; mute='#785F62';wine='#974456';teal='#216A65'
    im=Image.new('RGB',(2176,274+286*len(rows)+146),'#FAF8F4')
    draw=ImageDraw.Draw(im)
    def txt(x,y,text,size,color=ink,bold=False,align='l'):
        draw.text((x,y),text,font=font(size,bold),fill=color,anchor=align+'m')
    txt(58,65,'眼裂轮廓与眼角倾斜',56,ink,True)
    txt(2118,67,'正面中性表情   /   双眼平均值',29,wine,True,'r')
    txt(61,145,'取两眼虹膜下部金色亮区中心的水平间距为 D，统一显示比例。原图仅作裁切与等比缩放。',29,mute)
    cols=[(1170,'宽 / D','width_D','.3f'),(1320,'高 / D','height_D','.3f'),(1470,'宽高比','aspect','.2f'),
          (1625,'眼角倾斜','tilt_deg','+.1f'),(1810,'虹膜占宽','iris_width_ratio','.0%'),(2004,'下沿深线','lower_ink_pct','.0f')]
    txt(61,222,'图像来源',26,mute,True)
    txt(282,222,'眼部原图',26,mute,True)
    for x,label,_,_ in cols:txt(x,222,label,26,mute,True,'m')
    for i,(kind,sample) in enumerate(rows.items()):
        y=263+i*286
        color=teal if kind in ('ref','new') else wine if kind=='ue' else ink
        draw.rounded_rectangle((39,y,2137,y+272),radius=20,fill='#FFFFFF')
        txt(65,y+110,NAMES[kind],31,color,True)
        txt(65,y+170,f"D = {sample['D']} px",23,mute)
        image=images[kind]
        scaled=image.resize((804,round(804*image.height/image.width)),Image.Resampling.LANCZOS)
        im.paste(scaled,(277,y+(272-scaled.height)//2))
        for x,label,key,fmt in cols:
            val=format(sample['mean'][key],fmt)+dict(tilt_deg='°',lower_ink_pct='%').get(key,'')
            txt(x,y+134,val,39,color if key in ('tilt_deg','lower_ink_pct') else ink,True,'m')
    y=262+len(rows)*286
    txt(61,y+43,'眼角倾斜取内外侧眼白末端连线，正值表示外眼角较低。下沿深线表示虹膜底边附近深色线条的横向覆盖率。',27,ink)
    txt(61,y+97,'这些数值是图像近似值，受原图分辨率、光照、抗锯齿与颜色阈值影响。详细测点及阈值复测结果见测量记录。',25,mute)
    im.save(dest/'eyes.png')

def report(rows):
    lines=['# 中性正面眼形复测','',
       '以可见眼白界定横向轮廓，以虹膜附近的深色上睫线与下部色块界定中央高度。D 为两眼下部金色亮区重心的水平距离。数字为左右眼分别测量后取平均。','',
       '| 来源 | D（像素） | 宽 / D | 高 / D | 宽高比 | 虹膜占宽 | 眼角倾斜 | 三组阈值范围 | 下沿深线 |',
       '|---|---:|---:|---:|---:|---:|---:|---:|---:|']
    for key,row in rows.items():
        m=row['mean']
        tilts=[v['tilt_deg'] for v in row['white_tolerance_check'].values() if 'tilt_deg' in v]
        lines.append(f"| {NAMES[key]} | {row['D']} | {m['width_D']:.3f} | {m['height_D']:.3f} | {m['aspect']:.2f} | {m['iris_width_ratio']:.1%} | {m['tilt_deg']:+.1f}° | {min(tilts):+.1f}° 至 {max(tilts):+.1f}° | {m['lower_ink_pct']:.0f}% |")
    lines+=['','## 轮廓细分','',
       '横向以每只眼金色亮区重心为起点，向外和向内量到眼白末端。上距和下距以相同起点量到中央上缘和下缘。眼角位置按中央上缘为 0%、中央下缘为 100% 计算。','',
       '| 来源 | 向外 / D | 向内 / D | 上距 / D | 下距 / D | 外角位置 | 内角位置 | 内角突出 / D |',
       '|---|---:|---:|---:|---:|---:|---:|---:|']
    for key,row in rows.items():
        m=row['mean']
        drop='—' if m['inner_drop_D'] is None else f"{m['inner_drop_D']:.3f}"
        lines.append(f"| {NAMES[key]} | {m['outer_reach_D']:.3f} | {m['inner_reach_D']:.3f} | {m['upper_D']:.3f} | {m['lower_D']:.3f} | {m['outer_corner_frac']:.1%} | {m['inner_corner_frac']:.1%} | {drop} |")
    lines+=['','## 复核说明','',
       '- 仅适用此角色相似机位的正面中性截图。依据金色亮区识别，不依赖生成脚本的眼型参数。D 是对齐尺度，不能等同于真实瞳距。原画、无光照的 GLB 投影和 UE 成像各有差异。',
       '- 两眼分别测量。眼白条件为 G > 153、B > 166、B − R > −13。取每侧连通域最远端向内 0.010 D 的纵坐标中位数估计眼角，外侧低为正。复测把最后一个阈值改成 −9 和 −17，所得范围反映敏感性，非统计置信区间。',
       '- 以眼高 43% 至 58% 各行内外眼白间距的中位数估算虹膜宽。内角突出为眼白向内最远距离减去眼高 57% 至 71% 处向内距离中位数。',
       '- 在虹膜下缘中心左右各 0.12 D、上下各 0.026 D 内，统计至少有一个像素 G < 145 的列占比。此项对线宽、光照和抗锯齿敏感，仅辅助检查下缘处理。',
       '- 原图未作调色。原图 SHA-256、全部坐标、每侧测量、重测阈值及异常记录保存在 measurements.json。失去双侧眼白或金色亮区时应停用这一评估方式。']
    return '\n'.join(lines)+'\n'

def main():
    cli=argparse.ArgumentParser(description=__doc__)
    for opt in ('reference','raw','ue','out'):
        cli.add_argument('--'+opt,type=Path,required=True)
    cli.add_argument('--new',type=Path)
    args=cli.parse_args()
    cases={'ref':args.reference,'raw':args.raw,'ue':args.ue}
    if args.new:cases['new']=args.new
    rows={};images={}
    for kind,source in cases.items():
        rows[kind],images[kind]=analyse(source,kind)
    args.out.mkdir(parents=True,exist_ok=True)
    (args.out/'measurements.json').write_text(json.dumps(rows,indent=2,ensure_ascii=False)+'\n',encoding='utf8')
    (args.out/'report.md').write_text(report(rows),encoding='utf8')
    with (args.out/'metrics.csv').open('w',encoding='utf-8-sig',newline='') as fp:
        writer=csv.writer(fp)
        writer.writerow(['id','D_px',*rows['ref']['mean']])
        for key,row in rows.items():
            writer.writerow([key,row['D'],*row['mean'].values()])
    board(rows,images,args.out)
    print(args.out/'report.md')

if __name__=='__main__':main()
