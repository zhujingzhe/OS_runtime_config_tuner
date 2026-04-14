#!/usr/bin/env python3
import sys
from pathlib import Path

current_dir = Path(__file__).resolve().parent
project_root = current_dir.parent
src_path = project_root / "src"
sys.path.append(str(src_path))

from kernel_tuner.knowledge_pipeline.steps.recommender import BootParamRecommender


def main():
    model_name = "llama-3.3-70b"
    data_root = project_root / "data"

    source_path = data_root / f"LLM_process_paramter/{model_name}/select/boot_optimization_space.json"
    output_path = data_root / f"LLM_process_paramter/{model_name}/recommend/boot_recommendation_space.json"
    baseline_path = data_root / "experiments/default/default.json"
    target_profile_path = data_root / "inventory/target_machine_profile.json"

    tuning_goal = (
        "目标是性能优先的 boot 参数推荐：优先提升 syscall_ops_sec、ctx_switch_ops_sec、"
        "page_fault_ops_sec、mmap_ops_sec，并降低 sched_contention_sec、tcp_loopback_p99_usec、"
        "vfs_shm_p99_ns。对于安全缓解、节能、省电、休眠、审计等方向，不要默认保守；"
        "如果关闭、放宽或采用更激进配置更有利于性能，优先推荐更偏性能的值，只要不会明显增加不可启动风险。"
    )

    recommender = BootParamRecommender(model_name=model_name)
    recommender.recommend_params(
        source_path=str(source_path),
        output_path=str(output_path),
        tuning_goal=tuning_goal,
        target_profile_path=str(target_profile_path),
        baseline_path=str(baseline_path),
        batch_size=8,
        max_items=None,
        max_attempts=4,
    )


if __name__ == "__main__":
    main()