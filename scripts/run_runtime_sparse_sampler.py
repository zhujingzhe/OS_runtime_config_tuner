#!/usr/bin/env python3
import sys
from pathlib import Path

current_dir = Path(__file__).resolve().parent
project_root = current_dir.parent
src_path = project_root / "src"
sys.path.append(str(src_path))

from kernel_tuner.strategies.runtime_sparse.sampler import main


if __name__ == "__main__":
    main(sys.argv[1:])


#/home/zjz/miniconda3/bin/python /home/zjz/runtime_config/scripts/run_runtime_sparse_sampler.py --evaluator micro --trials 200 --repeats 3 --duration 8 --interval 1 --warmup-minutes 10