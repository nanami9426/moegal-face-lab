// Use meshoptimizer's topology- and attribute-aware collapse. Topological
// borders and all AutoFace vertices are fixed. Original UV wedges stay split.
import fs from 'node:fs';
import {MeshoptSimplifier as S} from 'meshoptimizer';
const [src,output,target='208000',rounds='8']=process.argv.slice(2);
await S.ready;
const bytes=fs.readFileSync(src), len=bytes.readUInt32LE(12);
const doc=JSON.parse(bytes.toString('utf8',20,20+len));
function attr(i){
  const a=doc.accessors[i],b=doc.bufferViews[a.bufferView],width={SCALAR:1,VEC2:2,VEC3:3}[a.type];
  const T={5126:Float32Array,5125:Uint32Array,5123:Uint16Array}[a.componentType];
  if (!width || !T || b.byteStride || a.sparse)throw Error('Unsupported input');
  return new T(bytes.buffer,bytes.byteOffset+28+len+(b.byteOffset||0)+(a.byteOffset||0),a.count*width);
}
const part=name=>doc.meshes[0].primitives.find(p=>doc.materials[p.material].name===name);
const body=part('AutoBody'),face=part('AutoFace');
const pos=attr(body.attributes.POSITION),uv=attr(body.attributes.TEXCOORD_0),normal=attr(body.attributes.NORMAL);
const tri=attr(body.indices),fixed=attr(face.indices),lock=new Uint8Array(pos.length/3);
for(const v of fixed)lock[v]=1;
const attributes=new Float32Array(lock.length*5);
for(let i=0;i<lock.length;i++){
  attributes[5*i]=uv[2*i];attributes[5*i+1]=uv[2*i+1];
  for(let j=0;j<3;j++)attributes[5*i+2+j]=normal[3*i+j];
}
const flags=['LockBorder','RegularizeLight'];
const weights=[.8,.8,.04,.04,.04];
if(Number(rounds)>0)flags.push('PreserveFolds');
let out,error;
const remap=S.generatePositionRemap(pos,3);
const audit=[];
for(let it=0;it<=Number(rounds);it++){
  [out,error]=S.simplifyWithAttributes(tri,pos,3,attributes,5,weights,lock,3*Number(target),1,flags);
  const table=new Map(),invalid=new Uint8Array(lock.length),N=lock.length;
  for(let i=0;i<out.length;i++){
    const a=remap[out[i]],b=remap[out[i%3===2?i-2:i+1]],key=Math.min(a,b)*N+Math.max(a,b);
    const count=(table.get(key)||0)+1;
    table.set(key,count);
    if(count>2){invalid[a]=1;invalid[b]=1}
  }
  let nBad=0;
  for(let i=0;i<invalid.length;i++)nBad+=invalid[i];
  console.log('pass',it,'faces',out.length/3,'nonmanifold vertices',nBad);
  audit.push(nBad);
  if(!nBad)break;
  if(it===Number(rounds))throw Error('Geometry remains nonmanifold, increase the target count.');
  const grown=invalid.slice();
  for(let i=0;i<tri.length;i+=3){
    const a=remap[tri[i]],b=remap[tri[i+1]],c=remap[tri[i+2]];
    if(invalid[a]||invalid[b]||invalid[c])grown[a]=grown[b]=grown[c]=1;
  }
  for(let i=0;i<lock.length;i++)if(grown[remap[i]])lock[i]=1;
}
fs.writeFileSync(output,Buffer.from(out.buffer,out.byteOffset,out.byteLength));
const meta={input_triangles:tri.length/3,output_triangles:out.length/3,error,flags,weights,nonmanifold_per_pass:audit,method:'meshoptimizer.simplifyWithAttributes'};
fs.writeFileSync(output+'.json',JSON.stringify(meta,null,2));
console.log(meta);
