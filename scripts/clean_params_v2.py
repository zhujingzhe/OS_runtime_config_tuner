#!/usr/bin/env python3
import sys
import os
from pathlib import Path

# Add src to python path to allow imports from kernel_tuner
current_dir = Path(__file__).resolve().parent
project_root = current_dir.parent
src_path = project_root / "src"
sys.path.append(str(src_path))

# Import new Cleaner classes
from kernel_tuner.knowledge_pipeline.steps.cleaner import BootParamCleaner, SysParamCleaner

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
    KB_ROOT = DATA_ROOT / "knowledge_base/linux-6.8"
    CONCURRENCY = 50
    PROMPT_BATCH_SIZE = 1
    
    # Process limit (None = Full, 20 = Test)
    LIMIT = None  # Set to a number for testing, e.g., 20

    print(f"=== Starting Cleaning Pipeline with model: {MODEL_NAME} ===")
    
    # === 2. Boot Parameters ===
    # Input: Standard Boot Params
    # Output: data/LLM_process_paramter/<model>/clean/boot_params.json
    
    boot_cleaner = BootParamCleaner(model_name=MODEL_NAME)
    boot_src = KB_ROOT / "boot_params/boot_params.json"
    boot_out = DATA_ROOT / f"LLM_process_paramter/{MODEL_NAME}/clean/boot_params.json"
    
    if boot_src.exists():
        print("\n--- Processing Boot Params ---")
        if not check_skip(boot_out):
            boot_cleaner.clean_params(
                source_path=str(boot_src),
                output_path=str(boot_out),
                batch_size=CONCURRENCY,
                prompt_batch_size=PROMPT_BATCH_SIZE,
                max_items=LIMIT
            )
    else:
        print(f"[Warn] Boot params source not found: {boot_src}")

    # === 3. Sysctl Parameters ===
    # Input: Remote Sysctl Dump
    # Output: data/LLM_process_paramter/<model>/clean/sysctl_params.json
    
    sysctl_cleaner = SysParamCleaner(model_name=MODEL_NAME, param_type="sysctl")
    sysctl_src = KB_ROOT / "sysctl_params/sysctl_params_remote.json"
    sysctl_out = DATA_ROOT / f"LLM_process_paramter/{MODEL_NAME}/clean/sysctl_params.json"
    
    if sysctl_src.exists():
        print("\n--- Processing Sysctl Params ---")
        if not check_skip(sysctl_out):
            sysctl_cleaner.clean_params(
                source_path=str(sysctl_src),
                output_path=str(sysctl_out),
                batch_size=CONCURRENCY,
                prompt_batch_size=PROMPT_BATCH_SIZE,
                max_items=LIMIT
            )
    else:
        print(f"[Warn] Sysctl source not found: {sysctl_src}")

    # === 4. Sysfs Parameters ===
    # Input: Remote Sysfs Dump
    # Output: data/LLM_process_paramter/{model}/clean/sysfs_params.json

    sysfs_cleaner = SysParamCleaner(model_name=MODEL_NAME, param_type="sysfs")
    sysfs_src = KB_ROOT / "sysfs_params/sysfs_params_remote.json"
    sysfs_out = DATA_ROOT / f"LLM_process_paramter/{MODEL_NAME}/clean/sysfs_params.json"

    if sysfs_src.exists():
        print("\n--- Processing Sysfs Params ---")
        if not check_skip(sysfs_out):
            sysfs_cleaner.clean_params(
                source_path=str(sysfs_src),
                output_path=str(sysfs_out),
                batch_size=CONCURRENCY,
                prompt_batch_size=PROMPT_BATCH_SIZE,
                max_items=LIMIT
            )
    else:
        print(f"[Warn] Sysfs source not found: {sysfs_src}")

    print("\n=== Pipeline Finished ===")

if __name__ == "__main__":
    main()
