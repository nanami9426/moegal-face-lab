"""拟合直立角色骨架并组装带蒙皮的 GLB。"""
import argparse,sys
from pathlib import Path
sys.dont_write_bytecode=True
sys.path.insert(0,str(Path(__file__).resolve().parent))
from fit import solve, check
from game import main as assemble

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--input',type=Path,required=True,help='Single primitive raw input GLB')
    p.add_argument('--texture',type=Path,required=True,help='Same character dual-material GLB')
    p.add_argument('--out',type=Path,required=True,help='Destination for Aoi.glb, mesh.json and skin/')
    p.add_argument('--target',type=int,default=208000,help='Body triangle budget, face is fixed')
    a=p.parse_args()
    check(a.input.is_file() and a.texture.is_file(),'Missing input file')
    check((a.out/'Aoi.glb').resolve() not in (a.input.resolve(),a.texture.resolve()),'Output collides with input')
    solve(a.input,a.out/'skin')
    assemble(a.texture,a.out/'skin',a.out,a.target)
