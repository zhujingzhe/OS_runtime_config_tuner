#!/usr/bin/env python3
import argparse
import json
import sys
from pathlib import Path


current_dir = Path(__file__).resolve().parent
project_root = current_dir.parent
src_path = project_root / "src"
sys.path.append(str(src_path))

from kernel_tuner.core.evaluation.os_capabilities import OSSystemCapabilities


def main():
    parser = argparse.ArgumentParser(description="Run OS capability vector benchmark over SSH")
    parser.add_argument("--repeats", type=int, default=12, help="How many repeated runs")
    parser.add_argument("--duration", type=int, default=15, help="Duration (seconds) per sub-test")
    parser.add_argument("--interval", type=int, default=1, help="Interval (seconds) between repeats")
    parser.add_argument("--output", type=str, default="", help="Optional output json path")
    args = parser.parse_args()

    print(
        f"Gathering OS Capability Vector with repeats={args.repeats}, duration_per_test={args.duration}s..."
    )

    caps = OSSystemCapabilities(duration_per_test=args.duration)
    try:
        summary = caps.get_capability_vector_with_repeats(
            repeats=args.repeats,
            interval_sec=args.interval,
        )
    finally:
        caps.close()

    print("\n=== System Capability Mean Vector (used for evaluation) ===")
    print(json.dumps(summary["final_mean_vector"], indent=4, ensure_ascii=False))

    print("\n=== Per-Metric Statistics (std / 95% CI / confidence) ===")
    print(json.dumps(summary["metrics_stats"], indent=4, ensure_ascii=False))

    if args.output:
        out_path = Path(args.output)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        with open(out_path, "w", encoding="utf-8") as f:
            json.dump(summary, f, indent=4, ensure_ascii=False)
        print(f"\n[Success] Summary saved to {out_path}")


if __name__ == "__main__":
    main()
