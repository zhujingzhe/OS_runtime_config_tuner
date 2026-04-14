#!/usr/bin/env python3
import sys
from pathlib import Path

# Add src to python path to allow imports from kernel_tuner
current_dir = Path(__file__).resolve().parent
project_root = current_dir.parent
src_path = project_root / "src"
sys.path.append(str(src_path))

from kernel_tuner.knowledge_pipeline.steps.selecter import (
    BootParamSelecter,
    SysctlParamSelecter,
    SysfsParamSelecter,
)


def check_skip(output_path):
    """If file exists and is not empty, skip."""
    path = Path(output_path)
    if path.exists() and path.stat().st_size > 0:
        print(f"[Skip] Output file already exists: {path}")
        return True
    return False


def main():
    # === 1. Configuration ===
    MODEL_NAME = "llama-3.3-70b"
    DATA_ROOT = project_root / "data"
    CONCURRENCY = 50
    PROMPT_BATCH_SIZE = 1
    ENABLE_COARSE_FILTER = False
    ENABLE_LLM_IRRELEVANT_TAG_PRUNE = False
    ENABLE_TARGET_HARD_FILTER = True
    ENABLE_SYSCTL_DOC_INJECTION = True
    SYSCTL_DOC_ROOT = (
        DATA_ROOT
        / "knowledge_base"
        / "reference_docs"
        / "linux"
        / "Documentation"
        / "admin-guide"
        / "sysctl"
    )
    SYSCTL_DOC_MAX_CHARS = 420
    REFRESH_TARGET_PROFILE = False
    PREFER_REMOTE_TARGET_PROFILE = True
    REQUIRE_REMOTE_TARGET_PROFILE = True

    # Process limit (None = Full, 20 = Test)
    LIMIT = None

    # Tuning goals (can be adjusted by scenario)
    BOOT_GOAL = "在保证系统稳定与可启动的前提下，提升通用高负载场景（Web/DB/AI）的吞吐与响应性能。"
    SYSCTL_GOAL = "提升网络与内存相关的系统吞吐、降低延迟，并兼顾稳定性。"
    SYSFS_GOAL = "针对 CPU、内存与 I/O 相关可调项构建初始搜索空间，优先考虑可量化的性能收益。"

    print(f"=== Starting Selection Pipeline with model: {MODEL_NAME} ===")

    # Base paths
    clean_root = DATA_ROOT / f"LLM_process_paramter/{MODEL_NAME}/clean"
    select_root = DATA_ROOT / f"LLM_process_paramter/{MODEL_NAME}/select"
    target_profile_path = DATA_ROOT / "inventory" / "target_machine_profile.json"

    # === 2. Boot Parameters Selection ===
    boot_selector = BootParamSelecter(model_name=MODEL_NAME)
    boot_src = clean_root / "boot_params.json"
    boot_out = select_root / "boot_optimization_space.json"
    boot_drop_log = select_root / "boot_params_dropped_log.json"

    if boot_src.exists():
        print("\n--- Selecting Boot Params ---")
        if not check_skip(boot_out):
            boot_selector.select_params(
                source_path=str(boot_src),
                output_path=str(boot_out),
                dropped_log_path=str(boot_drop_log),
                tuning_goal=BOOT_GOAL,
                batch_size=CONCURRENCY,
                prompt_batch_size=PROMPT_BATCH_SIZE,
                max_items=LIMIT,
                enable_coarse_filter=ENABLE_COARSE_FILTER,
                enable_llm_irrelevant_tag_prune=ENABLE_LLM_IRRELEVANT_TAG_PRUNE,
                target_profile_path=str(target_profile_path),
                refresh_target_profile=REFRESH_TARGET_PROFILE,
                prefer_remote_target_profile=PREFER_REMOTE_TARGET_PROFILE,
                require_remote_target_profile=REQUIRE_REMOTE_TARGET_PROFILE,
                enable_target_hard_filter=ENABLE_TARGET_HARD_FILTER,
            )
    else:
        print(f"[Warn] Boot clean source not found: {boot_src}")

    # === 3. Sysctl Parameters Selection ===
    sysctl_selector = SysctlParamSelecter(model_name=MODEL_NAME)
    sysctl_src = clean_root / "sysctl_params.json"
    sysctl_out = select_root / "sysctl_optimization_space.json"
    sysctl_drop_log = select_root / "sysctl_params_dropped_log.json"

    if sysctl_src.exists():
        print("\n--- Selecting Sysctl Params ---")
        if not check_skip(sysctl_out):
            sysctl_selector.select_params(
                source_path=str(sysctl_src),
                output_path=str(sysctl_out),
                dropped_log_path=str(sysctl_drop_log),
                tuning_goal=SYSCTL_GOAL,
                enable_sysctl_doc_injection=ENABLE_SYSCTL_DOC_INJECTION,
                sysctl_doc_root=str(SYSCTL_DOC_ROOT),
                sysctl_doc_max_chars=SYSCTL_DOC_MAX_CHARS,
                batch_size=CONCURRENCY,
                prompt_batch_size=PROMPT_BATCH_SIZE,
                max_items=LIMIT,
                enable_coarse_filter=ENABLE_COARSE_FILTER,
                enable_llm_irrelevant_tag_prune=ENABLE_LLM_IRRELEVANT_TAG_PRUNE,
                target_profile_path=str(target_profile_path),
                refresh_target_profile=REFRESH_TARGET_PROFILE,
                prefer_remote_target_profile=PREFER_REMOTE_TARGET_PROFILE,
                require_remote_target_profile=REQUIRE_REMOTE_TARGET_PROFILE,
                enable_target_hard_filter=ENABLE_TARGET_HARD_FILTER,
            )
    else:
        print(f"[Warn] Sysctl clean source not found: {sysctl_src}")

    # === 4. Sysfs Parameters Selection ===
    sysfs_selector = SysfsParamSelecter(model_name=MODEL_NAME)
    sysfs_src = clean_root / "sysfs_params.json"
    sysfs_out = select_root / "sysfs_optimization_space.json"
    sysfs_drop_log = select_root / "sysfs_params_dropped_log.json"

    if sysfs_src.exists():
        print("\n--- Selecting Sysfs Params ---")
        if not check_skip(sysfs_out):
            sysfs_selector.select_params(
                source_path=str(sysfs_src),
                output_path=str(sysfs_out),
                dropped_log_path=str(sysfs_drop_log),
                tuning_goal=SYSFS_GOAL,
                batch_size=CONCURRENCY,
                prompt_batch_size=PROMPT_BATCH_SIZE,
                max_items=LIMIT,
                enable_coarse_filter=ENABLE_COARSE_FILTER,
                enable_llm_irrelevant_tag_prune=ENABLE_LLM_IRRELEVANT_TAG_PRUNE,
                target_profile_path=str(target_profile_path),
                refresh_target_profile=REFRESH_TARGET_PROFILE,
                prefer_remote_target_profile=PREFER_REMOTE_TARGET_PROFILE,
                require_remote_target_profile=REQUIRE_REMOTE_TARGET_PROFILE,
                enable_target_hard_filter=ENABLE_TARGET_HARD_FILTER,
            )
    else:
        print(f"[Warn] Sysfs clean source not found: {sysfs_src}")

    print("\n=== Selection Pipeline Finished ===")


if __name__ == "__main__":
    main()
