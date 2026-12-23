from PIL import Image,ImageFont,ImageDraw
from pathlib import Path
from functools import lru_cache
import json,sys
import argparse
ap=argparse.ArgumentParser(description="Compare two sets of UE portraits at 1920x1200")
ap.add_argument('--reports',type=Path,help="Reports root with Character01/Portrait and Character02/Portrait")
ap.add_argument('--out',type=Path,required=True)
ap.add_argument('--references',nargs=2,type=Path,help="Optional Character01, Character02 frontal JPEGs")
ap.add_argument('--baseline',type=Path,nargs=2,help='Two baseline portrait folders in character order')
ap.add_argument('--candidate',type=Path,nargs=2,help='Two candidate portrait folders in character order')
args=ap.parse_args()
if args.reports:
    if args.baseline or args.candidate:ap.error('Use --reports or --baseline and --candidate')
    pairs=[]
    for i in (1,2):
        root=args.reports/f'Character0{i}/Portrait'
        directories=[root/'baseline',root/'candidate']
        if not all(d.is_dir() for d in directories):
            directories=sorted(d for d in root.iterdir() if (d/'front.png').is_file())
            if len(directories)!=2:ap.error('Provide two portrait folders per character')
        pairs.append(directories)
else:
    if not (args.baseline and args.candidate):ap.error('Supply --baseline and --candidate')
    pairs=list(zip(args.baseline,args.candidate))
labels=['基线','当前']
o=args.out
o.mkdir(parents=True,exist_ok=True)
ink='#24212d';gray='#675f66';green='#086557';red='#883b4a';paper='#faf8f5'
@lru_cache(None)
def font(s,b=True):
    return ImageFont.truetype('C:/Windows/Fonts/msyh'+('bd' if b else '')+'.ttc',s)
def txt(x,y,text,s=24,clr=ink,anchor='mm',bold=True):
    d.text((x,y),text,clr,font=font(s,bold),anchor=anchor)
def top(width,height,title,desc):
    global a,d
    a=Image.new('RGB',(width,height),paper);d=ImageDraw.Draw(a)
    txt(46,53,title,40,ink,'lm')
    txt(width-44,54,'UE 5.8   /   MToon Lit',24,green,'rm')
    txt(46,111,desc,23,gray,'lm',False)
    d.line((45,155,width-45,155),'#e1d8d9',2)
def view(i,v,name='front'):
    return Image.open(pairs[i-1][v]/f'{name}.png').convert('RGB')
def pic(image,box,x,y,width,height):
    a.paste(image.crop(box).resize((width,height),Image.Resampling.LANCZOS),(x,y))
def out(n):a.save(o/n)
def eyes():
    top(1600,1018,'眼睑、睫毛与眉形','同一角色左右对照。观察睫毛上方的浅色褶线、眼尾的收尖和刘海下的眉形。')
    for j,v in enumerate(range(2)):
        x=152+j*709
        txt(x+345,205,labels[v],30,red if j==0 else green)
        for k in range(2):
            i=k+1
            y=252+k*376
            if not j:txt(81,y+176,f'角色 0{i}',23,gray)
            pic(view(i,v), (615,280,1305,630),x,y,690,350)
    out('Eyes.png')
def profile():
    top(1650,1094,'口周侧面轮廓','左右各转 90°。两位角色采用相同的光照和中性表情，镜头对准鼻尖、上下唇和下巴。')
    for col,(v,angle) in enumerate([(0,'opposite'),(1,'opposite'),(0,'profile'),(1,'profile')]):
        x=140+col*365+int(col>=2)*17
        txt(x+175,207,labels[v]+'   /   '+('90°' if col<2 else '−90°'),24,red if v==0 else green)
        for i in (1,2):
            y=250+(i-1)*405
            if not col:txt(78,y+186,f'角色 0{i}',23,gray)
            cx=956 if col<2 else 964
            pic(view(i,v,angle),(cx-187,523,cx+187,938),x,y,350,388)
    out('Profile-UE.png')
def reference():
    top(1668,1062,'原画与角色外观','首列取自用户提供的两张正面原画。右侧两列为同一机位的 UE 截图，保留两个角色各自的虹膜、瞳孔与高光。')
    for col,title in enumerate(['原画',*labels]):
        x=142+col*496
        txt(x+239,202,title,27,green if col==2 else ink)
        for i in [1,2]:
            y=244+(i-1)*395
            if not col:
                txt(73,y+184,f'角色 0{i}',23,gray)
                ref=Image.open(args.references[i-1])
                box=(685,235,1043,513) if i==1 else (683,279,1045,560)
                pic(ref,box,x,y,478,372)
            else:
                pic(view(i,col-1),(546,230,1374,875),x,y,478,372)
    out('Reference.png')
def motion():
    top(1680,1314,'表情中的上睑与眉毛','同一表情按行比较。观察半闭时的上睑褶线与微笑时的眉形。')
    for j,name in enumerate(['微笑','半闭','转头 45°']):
        x=161+497*j
        txt(x+240,197,name,27)
        for k in range(4):
            i=1+k//2;v=k%2;y=232+255*k+int(k>=2)*23
            if j==0:
                txt(87,y+91,f'角色 0{i}',21,gray)
                txt(87,y+135,labels[v],29,green if v==1 else red)
            pic(view(i,v,['joy','half','oblique'][j]),(605,283,1315,635) if j!=2 else (644,280,1354,632),x,y,481,239)
    out('Expressions.png')
if __name__=='__main__':
    eyes()
    profile()
    motion()
    if args.references:reference()
