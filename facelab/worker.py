"""只承接已由本地服务校验的已排队作业。"""

import sys

from .config import load
from .jobs import execute

if __name__ == "__main__":
    execute(load(sys.argv[1]), sys.argv[2])
