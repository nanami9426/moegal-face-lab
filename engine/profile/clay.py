"""Direct triangle-normal clay render. GLBs are read-only, rest pose, +X camera."""
from pathlib import Path
import sys
sys.dont_write_bytecode=True
from profile_qa import Mesh,norm,require,mg,np,argparse,json
from PIL import Image,ImageFont,ImageDraw

def draw(ctx,m,o,w,size,zoom=1.,side=1,face_only=False):
    width,height=size
    # Fixed orthographic, exact +/-90 degrees. Profile faces left at +90.
    fb=ctx.framebuffer(ctx.texture(size,4,dtype='f4'),ctx.depth_renderbuffer(size))
    fb.use();fb.clear(0.,0.,0.,-1000.)
    ctx.enable_only(mg.CULL_FACE|mg.DEPTH_TEST)
    pg=ctx.program(vertex_shader="""#version 330
        in vec3 xyz;in vec3 n;
        uniform vec2 scale;uniform float side;
        out vec3 N;out float z;
        void main(){
            vec3 p=vec3(-side*xyz.z,xyz.y,side*xyz.x);
            N=vec3(-side*n.z,n.y,side*n.x);
            z=p.z;
            gl_Position=vec4(p.xy*scale,-p.z/12.,1.);
        }""",fragment_shader="""#version 330
        in vec3 N;in float z;out vec4 c;
        void main(){c=vec4(N,z);}
    """)
    sw=1.82*zoom
    pg['scale'].value=(2./sw,2./sw*width/height)
    pg['side'].value=side
    center=o+w*np.array([0.,.025*zoom,-.19*zoom])
    for i,part in enumerate(m.m.parts):
        if face_only and m.m.slots[i]!='AutoFace':continue
        p=(m.m.attr(i,'POSITION').astype('f8')*1000-center)/w
        t=m.m.read(part['indices']).reshape(-1,3)
        n=norm(p,t)
        # Clipping only horizontally/vertically, exact triangle bounds.
        q=p[t];half=np.array([sw*.5*height/width,sw*.5])
        visible=((q[:,:,1:].min(1)<=half)&(q[:,:,1:].max(1)>=-half)).all(1)&(side*n[:,0]>0.)
        vv=np.concatenate([q[visible],np.repeat(n[visible,None,:],3,axis=1)],2).astype('f4')
        if not len(vv):continue
        b=ctx.buffer(vv)
        vao=ctx.vertex_array(pg,[(b,'3f 3f','xyz','n')])
        vao.render();vao.release();b.release()
    # Screen-space contact occlusion. No modification of vertex positions/normals.
    fn=ctx.framebuffer(ctx.texture(size,3))
    fn.use();fn.clear(.93,.94,.95)
    ctx.enable_only(0)
    ph=ctx.program(vertex_shader="""#version 330
        void main(){
            vec2 p=vec2((gl_VertexID<<1)&2,gl_VertexID&2);
            gl_Position=vec4(p*2.-1.,0.,1.);
        }""",fragment_shader="""#version 330
        uniform sampler2D surf;uniform float pitch;
        out vec3 c;
        void main(){
            ivec2 u=ivec2(gl_FragCoord.xy);vec4 d=texelFetch(surf,u,0);
            if(d.w< -100.){c=vec3(.919,.928,.936);return;}
            vec3 N=normalize(d.xyz);
            vec3 light=normalize(vec3(-.62,.92,.43));
            vec3 fill=normalize(vec3(.56,.18,.84));
            float L=.16+.64*max(0.,dot(N,light))+.14*max(0.,dot(N,fill));
            L+=.08*pow(max(0.,dot(N,normalize(light+vec3(0.,0.,1.)))),16.);
            float shade=0.;
            float angle=6.2831853*fract(52.982*fract(dot(gl_FragCoord.xy,vec2(.0671,.00584))));
            for(int i=0;i<36;++i){
                float r=float(i+1)/36.;
                angle+=2.39996323;
                ivec2 step=ivec2(round(vec2(cos(angle),sin(angle))*(.004+.235*r*r)/pitch));
                ivec2 uv=u+step;
                if(any(lessThan(uv,ivec2(0)))||any(greaterThanEqual(uv,textureSize(surf,0))))continue;
                float nearZ=texelFetch(surf,uv,0).w;
                vec3 D=vec3(vec2(step)*pitch,nearZ-d.w);
                float a=length(D);
                if(a>.0001) shade+=max(0.,dot(D,N)/a-.025)*max(0.,1.-a/.39);
            }
            L*=exp(-3.3*shade/36.);
            c=pow(vec3(.804,.81,.823)*L,vec3(1./2.2));
        }
    """)
    ph['pitch'].value=sw/width
    fb.color_attachments[0].use()
    vao=ctx.vertex_array(ph,[]);vao.render(vertices=3)
    pixels=fn.read(components=3,alignment=1)
    im=Image.frombytes('RGB',size,pixels).transpose(Image.Transpose.FLIP_TOP_BOTTOM)
    vao.release();pg.release();ph.release();fn.release();fb.release()
    return im

def flat(paths,out,s=1,zoom=1.,side=1,face_only=False,size=(600,690)):
    out.mkdir(exist_ok=True,parents=True)
    ctx=mg.create_standalone_context(require=330)
    n=Mesh(paths[0]);models=[n]+[Mesh(t,n) for t in paths[1:]]
    o,w=models[1].o,models[1].w
    images=[]
    for i,m in enumerate(models):
        im=draw(ctx,m,o,w,tuple(k*s for k in size),zoom,side,face_only)
        if s!=1:im=im.resize(size,Image.Resampling.LANCZOS)
        im.save(out/f'view_{i}.png')
        images.append(im)
    ctx.release()
    return images


from profile_qa import analysis
def table(rows,names):
    lines=['# 口周几何与侧面轮廓','',
        '中性姿态，长度单位为毫米。表中最深后缩取正值。深度断差按边界两侧额外偏离原曲面的绝对值统计，角度单位为度。','',
        '| 角色 | 模型 | 口周最深后缩 | 侧面最深后缩 | 侧面最大前移 | 外缘断差 P95 | 内缘断差 P95 | 桥接折角 P95 / 最大 | 口线外侧轮廓最大转角 |',
        '| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |']
    for label,data in rows:
        orig=data['records'][0]['original_outside_lip_bend_deg']['max']
        lines.append(f'| {label} | {names[0]} | — | — | — | — | — | — | {orig:.2f} |')
        for j,r in enumerate(data['records']):
            a=r['surface_shift_mm']['all_skin'];b=r['side_shift_mm'];edges=r['edges_deg'];d=edges['bridge']
            e,f=[edges[k+'_join']['depth_step_excess_abs_mm']['p95'] for k in ['outer','inner']]
            peak=r['generated_outside_lip_bend_deg']['max']
            lines.append(f"| {label} | {names[j+1]} | {max(0,-a['min']):.3f} | {max(0,-b['min']):.3f} | {max(0,b['max']):.3f} | {e:.3f} | {f:.3f} | {d['p95']:.2f} / {d['max']:.2f} | {peak:.2f} |")
    lines+=['','## 文件指纹','']
    for label,data in rows:
        for j,sha in enumerate([data['source_sha256']]+[r['sha256'] for r in data['records']]):
            lines.append(f"- {label} · {names[j]}  \x60{sha}\x60")
    return '\n'.join(lines)+'\n'

def montage(args):
    rows=args.row;names=args.columns;count=len(names);margin=54;gutter=17
    W,H=638,782
    width=2*margin+count*(W+gutter)-gutter
    stride=H+120
    height=227+stride*len(rows)+45
    page=Image.new('RGB',(width,height),'#fcfcfb')
    d=ImageDraw.Draw(page)
    ink='#172630';muted='#525e67';accent='#0b7065'
    def label(x,y,t,size=26,color=ink,bold=False,anchor='lm'):
        font=ImageFont.truetype(str(args.font_bold if bold else args.font),size)
        d.text((x,y),str(t),fill=color,font=font,anchor=anchor)
    label(margin,61,'口周轮廓对照',47,ink,True)
    label(width-margin,61,'90° 正交侧视    /    中性姿态',27,muted,False,'rm')
    label(margin,123,'按真实三角面计算法线。同一角色的灰模使用相同机位、比例和光照。',24,muted)
    d.line((margin,166,width-margin,166),'#cbd2d3',2)
    args.out.mkdir(exist_ok=True,parents=True)
    measurements=[]
    for col,name in enumerate(names):
        x=margin+col*(W+gutter)
        label(x+W//2,205,name,29,accent if col==count-1 else ink,True,'mm')
    for i,row in enumerate(rows):
        require(len(row)==count+1,'One label followed by one GLB for each comparison column expected')
        title=row[0];paths=list(map(Path,row[1:]))
        folder=args.out/f'row_{i+1}'
        data=analysis(paths[0],paths[1:],folder,args.size)
        measurements.append((title,data))
        imgs=flat(paths,folder,s=args.samples,side=args.side,size=(W,H))
        y0=242+stride*i
        for j,im in enumerate(imgs):
            x=margin+j*(W+gutter)
            page.paste(im,(x,y0))
            h=y0+H+43
            if j==0:
                label(x+16,h,title,27,ink,True)
                label(x+W-18,h,'原始轮廓基准',24,muted,False,'rm')
            else:
                q=data['records'][j-1]
                gap=max(0.,-q['side_shift_mm']['min'])
                angle=q['edges_deg']['bridge']['p95']
                d.line((x-gutter//2,h-17,x-gutter//2,h+17),'#cbd2d3',1)
                label(x+18,h,f'最大后缩  {gap:.2f} mm',25,accent if j==count-1 else ink,True)
                label(x+W-18,h,f'桥接折角 P95  {angle:.1f}°',23,muted,False,'rm')
        d.line((margin,y0+H+84,width-margin,y0+H+84),'#d9dede',1)
    label(margin,height-40,'最大后缩按侧面轮廓相对原始基准计算。桥接折角取口周过渡区域相邻三角面夹角的第 95 百分位。',22,muted)
    page.save(args.out/'Profile.png')
    (args.out/'summary.md').write_text(table(measurements,names),encoding='utf8')
    (args.out/'camera.json').write_text(json.dumps(dict(side_degrees=90*args.side,orthographic=True,pixels=[W,H],
        linear_supersampling=args.samples,columns=names,span_width_in_mouth_widths=1.82,
        crop_center_offset_in_mouth_widths=[0,.025,-.19]),indent=2,ensure_ascii=False),encoding='utf8')

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--row',action='append',nargs='+',required=True,metavar='ROLE_OR_PATH')
    p.add_argument('--columns',nargs='+',default=['生成口腔前','对照模型','待测模型'])
    p.add_argument('--out',type=Path,required=True)
    p.add_argument('--samples',type=int,default=3,help='linear supersampling per output axis')
    p.add_argument('--size',type=int,default=1536,help='depth measurement raster size')
    p.add_argument('--side',type=int,choices=(1,-1),default=1)
    p.add_argument('--font',type=Path,default=Path('C:/Windows/Fonts/msyh.ttc'))
    p.add_argument('--font-bold',type=Path,default=Path('C:/Windows/Fonts/msyhbd.ttc'))
    montage(p.parse_args())

