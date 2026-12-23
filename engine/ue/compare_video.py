"""Assemble four UE MToon captures from mix_clip.py, preserving exact in-engine frames."""
from pathlib import Path
import json,subprocess
from PIL import Image, ImageFont,ImageDraw
from functools import lru_cache
import argparse
ap=argparse.ArgumentParser(description="Compare baseline and candidate MToon captures for two characters")
ap.add_argument('--sequences',type=Path,nargs=4,help="Interleaved baseline and candidate directories for each character")
ap.add_argument('--traces',type=Path,nargs=4,required=True,help="Corresponding four trace.json files")
ap.add_argument('--out',type=Path,required=True)
ap.add_argument('--ffmpeg',default='ffmpeg')
ap.add_argument('--baseline',type=Path,nargs=2,help='Two baseline MixClip folders in character order')
ap.add_argument('--candidate',type=Path,nargs=2,help='Two candidate MixClip folders in character order')
args=ap.parse_args()
if args.baseline or args.candidate:
    if args.sequences or not (args.baseline and args.candidate):ap.error('Supply both sides without --sequences')
    args.sequences=[p for pair in zip(args.baseline,args.candidate) for p in pair]
if not args.sequences:ap.error('Supply --baseline and --candidate, or --sequences')
o=args.out
o.mkdir(parents=True,exist_ok=True)
def frames(i,new):return args.sequences[2*(i-1)+int(new)]
traces=[json.loads(f.read_bytes()) for f in args.traces]
assert len(set(x['command_sha256'] for x in traces))==1
for k,x in enumerate(traces):
    assert x['mtoon'] and x['regional_mix'] and x['frames']==240
    for row in x['timeline']:
        f=row['frame'];v=row['targets']
        if f==30:assert v.get('TongueUp',0)>.995
        if k%2 and f in (90,150,200,225):assert v.get('JoyMouth',0)>=.399 and v.get('JoyBrow')==1
        if k%2 and f in (192,208):assert v.get('BlinkMid_R')==1 and v.get('BlinkMid_L')==1
        if k%2 and f==225:assert v.get('JoyLid_L')==1 and v.get('JoyLid_R',0)==0
ink='#282331';red='#933f52';green='#126e60';gray='#605c65';paper='#fbf8f5'
@lru_cache(None)
def font(size,bold):
    return ImageFont.truetype('C:/Windows/Fonts/msyh'+('bd' if bold else '')+'.ttc',size)
def txt(im,x,y,t,size=26,color=ink,anchor='mm',bold=True):
    ImageDraw.Draw(im).text((x,y),t,font=font(size,bold),fill=color,anchor=anchor)
def image(i,n,f):
    return Image.open(frames(i,n)/f'{f:04}.png').convert('RGB')
def front(im):
    return im.crop((414,217,866,556))
def video():
    exe=args.ffmpeg
    # Both rows rendered at the same frame numbers; slow replay repeats only actual UE frames.
    enc=subprocess.Popen([exe,'-v','error','-y','-f','rawvideo','-pix_fmt','rgb24','-s','1152x984','-r','30','-i','pipe:0','-preset','veryfast','-c:v','libx264','-crf','14','-pix_fmt','yuv420p','-movflags','+faststart',str(o/'UE-Compare.mp4')],stdin=subprocess.PIPE)
    a=Image.new('RGB',(1152,984),paper)
    txt(a,292,36,'基线',29,red);txt(a,860,36,'当前',29,green)
    for start,end,step in [(0,240,1),(16,46,2),(75,110,2),(134,169,2),(188,208,2)]:
        for f in range(start,end):
            b=a.copy()
            for row,i in enumerate([1,2]):
                for n in (0,1):
                    im=front(image(i,n,f)).resize((556,417),Image.Resampling.LANCZOS)
                    b.paste(im,(14+568*n,72+row*428))
            l=['张口与抬舌','微笑说话与眨眼','侧转 48°  ·  微笑说话与眨眼','慢眨与单眨'][f//60]
            txt(b,26,951,l,23,ink,'lm')
            txt(b,1124,951,('原速' if step==1 else '半速回放')+'     /     UE 5.8   MToon Lit',21,gray,'rm')
            for _ in range(step):enc.stdin.write(b.tobytes())
    enc.stdin.close();assert enc.wait()==0
if __name__=='__main__':
    video()