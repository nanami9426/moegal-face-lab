"""比较同一角色减面前后的几何、接缝和外观。"""
from pathlib import Path
import sys
sys.dont_write_bytecode=True
sys.path.insert(0,str(Path(__file__).resolve().parent))
from fit import LIB
import audit
if __name__=='__main__':
    audit.SRC=Path(sys.argv[1]).resolve()
    audit.FOLDER=Path(sys.argv[2]).resolve()
    audit.main()
