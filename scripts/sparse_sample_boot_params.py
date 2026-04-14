#!/usr/bin/env python3
# Usage examples:
# /home/zjz/miniconda3/bin/python scripts/sparse_sample_boot_params.py --trials 20 --history data/experiments/boot_sparse/history.json --baseline-file data/experiments/default/default.json
# /home/zjz/miniconda3/bin/python scripts/sparse_sample_boot_params.py --trials 1000 --history data/experiments/boot_sparse/history.json --baseline-file data/experiments/default/default.json
# /home/zjz/miniconda3/bin/python scripts/sparse_sample_boot_params.py --dry-run --trials 10 --history data/experiments/boot_sparse/history.json --baseline-file data/experiments/default/default.json
import sys
from pathlib import Path

current_dir = Path(__file__).resolve().parent
project_root = current_dir.parent
src_path = project_root / "src"
sys.path.append(str(src_path))

from kernel_tuner.strategies.boot_sparse.sampler import main


if __name__ == "__main__":
    main()
