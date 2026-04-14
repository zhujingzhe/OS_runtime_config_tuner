#!/usr/bin/env python3
import argparse
import json
import sys
from pathlib import Path

current_dir = Path(__file__).resolve().parent
project_root = current_dir.parent
src_path = project_root / "src"
sys.path.append(str(src_path))

from kernel_tuner.knowledge_pipeline.steps.target_machine_profile import (
    TargetMachineProfileCollector,
)


def main():
    parser = argparse.ArgumentParser(description="Collect target machine profile into data/inventory")
    parser.add_argument(
        "--output",
        type=str,
        default=str(project_root / "data" / "inventory" / "target_machine_profile.json"),
        help="Output profile path",
    )
    parser.add_argument(
        "--local-only",
        action="store_true",
        help="Collect from local machine only (disable remote probing)",
    )
    parser.add_argument(
        "--refresh",
        action="store_true",
        help="Force refresh even if output already exists",
    )
    parser.add_argument(
        "--allow-local-fallback",
        action="store_true",
        help="Allow local fallback when remote collection fails (default: disabled)",
    )
    args = parser.parse_args()

    collector = TargetMachineProfileCollector(project_root=project_root)
    profile = collector.ensure_profile(
        path=args.output,
        refresh=args.refresh,
        prefer_remote=not args.local_only,
        require_remote=(not args.local_only) and (not args.allow_local_fallback),
    )

    print(json.dumps(profile, indent=2, ensure_ascii=False))
    print(f"\n[Success] Target machine profile saved to: {Path(args.output).resolve()}")


if __name__ == "__main__":
    main()
