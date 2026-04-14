#!/usr/bin/env python3
import sys
from pathlib import Path

current_dir = Path(__file__).resolve().parent
project_root = current_dir.parent
src_path = project_root / "src"
sys.path.append(str(src_path))

from kernel_tuner.strategies.boot_sparse.sampler import main


if __name__ == "__main__":
    main(sys.argv[1:])