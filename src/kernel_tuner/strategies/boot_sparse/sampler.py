"""
Boot sparse sampling - simplified entry point.

This module re-exports public APIs from split modules for backward compatibility.
Core functionality has been split into:
- sampler_config.py: Constants, evaluators, and blacklist
- sampler_data.py: Data loading and persistence
- sampler_core.py: Sampling core logic
- sampler_evaluation.py: Scoring and evaluation
- sampler_cli.py: Command-line interface
"""

from __future__ import annotations

# Re-export configuration and evaluators
from .sampler_config import (
    LEGACY_METRIC_DIRECTIONS,
    BOOT_RUNTIME_SEARCH_CONTROLS,
    DEFAULT_BOOT_SAMPLING_VALUE_BLACKLIST,
    BOOT_SAMPLING_VALUE_BLACKLIST,
    resolve_metric_directions,
    build_evaluator,
    normalize_boot_name,
    is_blacklisted_sampled_value,
    load_sampling_value_blacklist,
)

# Re-export data loading utilities
from .sampler_data import (
    save_json,
    append_json_history,
    append_json_rows,
    load_json_history,
    load_json_histories,
    parse_csv_paths,
    normalize_sampling_strategy,
    resolve_strategy_history_path,
    resolve_usage_history_paths,
    build_param_usage_counts,
    load_boot_space,
    load_recommendation_index,
    load_importance_index,
    normalize_scalar,
)

# Re-export core sampling functions
from .sampler_core import (
    filter_space,
    sample_one_value,
    sparse_sample_candidate,
    sparse_sample_candidate_with_trace,
    is_valid_boot_name,
    parse_selected_metrics,
    apply_runtime_search_controls,
)

# Re-export evaluation functions
from .sampler_evaluation import (
    compute_score,
    extract_confidence,
    run_warmup_measurement,
    should_record_dangerous_combo,
    is_fatal_sampling_error,
    should_stop_sampling_run,
    build_fatal_error_record,
    build_dangerous_combo_record,
)

# Re-export CLI entry point
from .sampler_cli import (
    build_arg_parser,
    main,
    create_ssh,
)

__all__ = [
    # Config
    "LEGACY_METRIC_DIRECTIONS",
    "BOOT_RUNTIME_SEARCH_CONTROLS",
    "DEFAULT_BOOT_SAMPLING_VALUE_BLACKLIST",
    "BOOT_SAMPLING_VALUE_BLACKLIST",
    "resolve_metric_directions",
    "build_evaluator",
    "normalize_boot_name",
    "is_blacklisted_sampled_value",
    "load_sampling_value_blacklist",
    # Data
    "save_json",
    "append_json_history",
    "append_json_rows",
    "load_json_history",
    "load_json_histories",
    "parse_csv_paths",
    "normalize_sampling_strategy",
    "resolve_strategy_history_path",
    "resolve_usage_history_paths",
    "build_param_usage_counts",
    "load_boot_space",
    "load_recommendation_index",
    "load_importance_index",
    "normalize_scalar",
    # Core
    "filter_space",
    "sample_one_value",
    "sparse_sample_candidate",
    "sparse_sample_candidate_with_trace",
    "is_valid_boot_name",
    "parse_selected_metrics",
    "apply_runtime_search_controls",
    # Evaluation
    "compute_score",
    "extract_confidence",
    "run_warmup_measurement",
    "should_record_dangerous_combo",
    "is_fatal_sampling_error",
    "should_stop_sampling_run",
    "build_fatal_error_record",
    "build_dangerous_combo_record",
    # CLI
    "build_arg_parser",
    "main",
    "create_ssh",
]
