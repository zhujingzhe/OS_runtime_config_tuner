#!/usr/bin/env python3
import sys
from pathlib import Path

current_dir = Path(__file__).resolve().parent
project_root = current_dir.parent
src_path = project_root / "src"
sys.path.append(str(src_path))

from kernel_tuner.strategies.boot_sparse.importance import main


if __name__ == "__main__":
    argv = [
        "--history",
        "data/experiments/runtime_sparse/history.json",
        "--history-files",
        "",
        "--space",
        "data/experiments/runtime_sparse/runtime_space.json",
        "--baseline-file",
        "data/experiments/runtime_sparse/default.json",
        "--output",
        "data/experiments/runtime_sparse/importance_report.json",
        "--metric-set",
        "micro",
    ]
    main(argv)
