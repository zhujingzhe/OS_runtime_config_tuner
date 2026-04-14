"""Command-line interface for boot sparse sampling."""

from __future__ import annotations

import argparse
import json
import random
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from ...remote.loadconfig import load_remote_config, resolve_remote_settings
from ...remote.ssh_manager import SSHManager
from ...actuators.grub_controller import GrubController

from .sampler_config import (
    resolve_metric_directions,
    build_evaluator,
    normalize_boot_name,
    load_sampling_value_blacklist,
    BOOT_SAMPLING_VALUE_BLACKLIST,
)
from .sampler_data import (
    save_json,
    append_json_history,
    append_json_rows,
    load_json_histories,
    load_boot_space,
    load_recommendation_index,
    load_importance_index,
    parse_csv_paths,
    normalize_sampling_strategy,
    resolve_strategy_history_path,
    resolve_usage_history_paths,
    build_param_usage_counts,
)
from .sampler_core import (
    filter_space,
    sparse_sample_candidate_with_trace,
    parse_selected_metrics,
    _token_for_param,
)
from .sampler_evaluation import (
    compute_score,
    extract_confidence,
    run_warmup_measurement,
    _load_baseline_from_file,
    should_record_dangerous_combo,
    is_fatal_sampling_error,
    should_stop_sampling_run,
    build_fatal_error_record,
    build_dangerous_combo_record,
)


def create_ssh() -> SSHManager:
    """Create and connect SSH manager from remote config."""
    cfg = load_remote_config()
    settings = resolve_remote_settings(cfg)
    ssh = SSHManager(
        host=settings.host,
        port=settings.port,
        username=settings.username,
        password=settings.password,
        key_filename=settings.key_filename,
    )
    ssh.connect()
    return ssh


def build_arg_parser() -> argparse.ArgumentParser:
    """Build command-line argument parser."""
    parser = argparse.ArgumentParser(description="Sparse sampling + evaluation for boot optimization space")
    parser.add_argument(
        "--space",
        default="data/LLM_process_paramter/llama-3.3-70b/select/boot_optimization_space.json",
        help="boot optimization space json path",
    )
    parser.add_argument("--trials", type=int, default=20)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--active-ratio", type=float, default=0.08, help="fraction of parameters activated each trial")
    parser.add_argument("--min-params", type=int, default=2)
    parser.add_argument("--max-params", type=int, default=16)
    parser.add_argument("--cmdline-budget", type=int, default=1024, help="max bytes budget for sampled cmdline delta")
    parser.add_argument(
        "--balance-alpha",
        type=float,
        default=1.0,
        help="inverse-frequency balance strength (0=uniform random, larger=more favor under-sampled params)",
    )
    parser.add_argument("--repeats", type=int, default=8)
    parser.add_argument("--duration", type=int, default=8)
    parser.add_argument("--interval", type=int, default=1)
    parser.add_argument(
        "--warmup-repeats",
        type=int,
        default=1,
        help="number of warmup evaluation repeats before formal trials; warmup is not recorded",
    )
    parser.add_argument(
        "--no-warmup",
        action="store_true",
        help="skip the pre-sampling warmup evaluation",
    )
    parser.add_argument("--selected-metrics", type=str, default="", help="comma-separated metrics to evaluate")
    parser.add_argument(
        "--evaluator",
        type=str,
        default="micro",
        choices=["legacy", "micro"],
        help="evaluation suite: legacy=os_capabilities, micro=micro_capabilities",
    )
    parser.add_argument("--max-risk", type=str, default="medium", choices=["low", "medium", "high"])
    parser.add_argument("--allow-unknown-explicit", action="store_true")
    parser.add_argument("--no-require-explicit", action="store_true", help="allow requires_explicit_set=false items")
    parser.add_argument(
        "--allow-needs-search-confirmation",
        action="store_true",
        help="include params marked as needs_search_confirmation=true in sparse sampling",
    )
    parser.add_argument("--dry-run", action="store_true", help="sample only, do not reboot/evaluate")
    parser.add_argument("--setup", action="store_true", help="prepare one-shot grub env and exit")
    parser.add_argument(
        "--sampling-strategy",
        default="random",
        choices=["random", "llm", "importance"],
        help="sampling strategy: pure random/history-balanced, llm preference, or tree-model importance guided",
    )
    parser.add_argument(
        "--history",
        default="",
        help="explicit history json path; if omitted, write to data/experiments/boot_sparse/history.<strategy>.json",
    )
    parser.add_argument(
        "--usage-history-files",
        default="",
        help="comma-separated history files used only for usage-count balancing; default is current strategy history file",
    )
    parser.add_argument(
        "--baseline-file",
        default="data/experiments/default/default.micro.json",
        help="baseline json file path (required by default; sampler will not re-measure baseline unless explicitly allowed)",
    )
    parser.add_argument(
        "--measure-baseline-if-missing",
        action="store_true",
        help="if baseline file is missing, measure baseline once and save it to --baseline-file",
    )
    parser.add_argument(
        "--dangerous-combos",
        default="data/experiments/boot_sparse/dangerous_combos.json",
        help="json file to append reboot/boot-failure parameter combinations",
    )
    parser.add_argument(
        "--fatal-errors",
        default="data/experiments/boot_sparse/fatal_errors.json",
        help="json file to append fatal sampling errors that should stop further trials",
    )
    parser.add_argument(
        "--recommend-file",
        default="data/LLM_process_paramter/llama-3.3-70b/recommend/boot_recommendation_space.json",
        help="optional LLM recommendation space json path",
    )
    parser.add_argument(
        "--recommend-avoid-penalty",
        type=float,
        default=0.85,
        help="penalty strength applied to parameters marked recommended_action=avoid",
    )
    parser.add_argument(
        "--importance-file",
        default="data/experiments/boot_sparse/importance_report.json",
        help="optional importance report path",
    )
    parser.add_argument(
        "--importance-bad-penalty",
        type=float,
        default=0.85,
        help="penalty strength for parameters/values that importance report marks as bad-config signals",
    )
    parser.add_argument(
        "--sampling-blacklist-file",
        default="data/inventory/boot_sampling_value_blacklist.json",
        help="json map of sampled value blacklist, e.g. {\"param\": [\"blocked_value\"]}",
    )
    return parser


def main(argv: Optional[List[str]] = None):
    """Main entry point for boot sparse sampling CLI."""
    global BOOT_SAMPLING_VALUE_BLACKLIST

    parser = build_arg_parser()
    args = parser.parse_args(argv)

    project_root = Path(__file__).resolve().parents[4]
    rng = random.Random(args.seed)
    selected_metrics = parse_selected_metrics(args.selected_metrics)
    strategy = normalize_sampling_strategy(args.sampling_strategy)
    metric_directions = resolve_metric_directions(args.evaluator)

    space_path = (project_root / args.space).resolve()
    history_path = resolve_strategy_history_path(project_root, strategy, args.history)
    usage_history_paths = resolve_usage_history_paths(project_root, args.usage_history_files, history_path)
    dangerous_combos_path = (project_root / args.dangerous_combos).resolve()
    fatal_errors_path = (project_root / args.fatal_errors).resolve()
    recommend_path = (project_root / args.recommend_file).resolve()
    importance_path = (project_root / args.importance_file).resolve()
    sampling_blacklist_path = (project_root / args.sampling_blacklist_file).resolve()

    BOOT_SAMPLING_VALUE_BLACKLIST = load_sampling_value_blacklist(sampling_blacklist_path)
    blacklist_entries = sum(len(values) for values in BOOT_SAMPLING_VALUE_BLACKLIST.values())
    print(
        f"Loaded sampling blacklist: params={len(BOOT_SAMPLING_VALUE_BLACKLIST)}, "
        f"entries={blacklist_entries}, file={sampling_blacklist_path}"
    )

    history_rows = load_json_histories(usage_history_paths)
    usage_counts = build_param_usage_counts(history_rows)
    print(
        f"Loaded usage history rows={len(history_rows)}, tracked_params={len(usage_counts)}, "
        f"strategy={strategy}, write_history={history_path}, usage_histories={[str(path) for path in usage_history_paths]}"
    )

    recommendation_index: Dict[str, Dict[str, Any]] = {}
    if strategy == "llm" and recommend_path.exists():
        recommendation_index = load_recommendation_index(recommend_path)
        print(f"Loaded recommend priors: {len(recommendation_index)} params from {recommend_path}")
    elif strategy == "llm":
        print(f"Recommend priors not found, fallback to random/history-balanced sampling: {recommend_path}")
        strategy = "random"

    importance_index: Dict[str, Any] = {}
    if strategy == "importance" and importance_path.exists():
        importance_index = load_importance_index(importance_path)
        tracked_params = len(importance_index.get("parameter_scores", {})) if isinstance(importance_index, dict) else 0
        tracked_values = len(importance_index.get("enum_value_scores", {})) if isinstance(importance_index, dict) else 0
        print(
            f"Loaded importance priors: params={tracked_params}, values={tracked_values} from {importance_path}"
        )
    elif strategy == "importance":
        print(f"Importance priors not found, fallback to random/history-balanced sampling: {importance_path}")
        strategy = "random"

    raw_space = load_boot_space(space_path)
    space = filter_space(
        raw_space,
        require_explicit=not args.no_require_explicit,
        allow_unknown_explicit=args.allow_unknown_explicit,
        max_risk=args.max_risk,
        skip_needs_search_confirmation=not args.allow_needs_search_confirmation,
    )
    print(f"Loaded boot space: raw={len(raw_space)}, filtered={len(space)} from {space_path}")

    if args.setup:
        ssh = create_ssh()
        try:
            ctrl = GrubController(ssh)
            ctrl.setup_one_shot_boot_env()
            print("[Setup] one-shot grub env prepared")
        finally:
            ssh.close()
        return

    baseline_file = (project_root / args.baseline_file).resolve()
    if baseline_file.exists():
        baseline_vec, baseline_conf = _load_baseline_from_file(baseline_file, metric_directions)
        print(f"[Baseline] loaded from file: {baseline_file}")
    else:
        if not args.measure_baseline_if_missing:
            raise FileNotFoundError(
                "baseline file not found. Sampling flow does not re-measure baseline by default. "
                "Provide an existing --baseline-file or pass --measure-baseline-if-missing once. "
                f"missing: {baseline_file}"
            )

        print(f"[Baseline] missing file, measuring once and saving to: {baseline_file}")
        baseline_eval = build_evaluator(args.evaluator, args.duration)
        try:
            baseline_summary = baseline_eval.get_capability_vector_with_repeats(
                repeats=max(1, args.repeats),
                interval_sec=max(0, args.interval),
                selected_metrics=selected_metrics,
            )
        finally:
            baseline_eval.close()

        baseline_vec = baseline_summary["final_mean_vector"]
        baseline_conf = extract_confidence(baseline_summary)
        baseline_payload = {
            "final_mean_vector": baseline_summary.get("final_mean_vector", {}),
            "metrics_stats": baseline_summary.get("metrics_stats", {}),
            "evaluator": args.evaluator,
            "duration": int(args.duration),
            "repeats": int(args.repeats),
            "interval": int(args.interval),
            "selected_metrics": selected_metrics,
            "created_at": datetime.now().isoformat(),
        }
        save_json(baseline_file, baseline_payload)
        print(f"[Baseline] saved to file: {baseline_file}")

    if not args.dry_run and not args.no_warmup:
        run_warmup_measurement(
            evaluator_name=args.evaluator,
            duration=int(args.duration),
            repeats=int(args.warmup_repeats),
            interval=int(args.interval),
            selected_metrics=selected_metrics,
        )

    run_id = datetime.now().strftime("%Y%m%dT%H%M%S")

    best_score = float("-inf")
    best_record = None

    for trial_idx in range(1, args.trials + 1):
        params, sampling_trace = sparse_sample_candidate_with_trace(
            space,
            rng,
            strategy=strategy,
            active_ratio=max(0.01, float(args.active_ratio)),
            min_params=max(1, args.min_params),
            max_params=max(1, args.max_params),
            cmdline_budget=max(64, int(args.cmdline_budget)),
            usage_counts=usage_counts,
            balance_alpha=float(args.balance_alpha),
            recommendation_index=recommendation_index,
            recommend_avoid_penalty=float(args.recommend_avoid_penalty),
            importance_index=importance_index,
            importance_bad_penalty=float(args.importance_bad_penalty),
        )
        if not params:
            print(f"[Trial {trial_idx}] empty params after default-skip and budget pack, skip")
            continue

        cmdline_delta = " ".join([_token_for_param(k, v) for k, v in params.items()])
        print(
            f"[Trial {trial_idx}] sampled={len(params)} params, "
            f"delta_len={len(cmdline_delta)} bytes / budget={args.cmdline_budget}"
        )

        start_ts = datetime.now().isoformat()
        status = "sampled" if args.dry_run else "success"
        metrics = None
        metrics_confidence = None
        overall_confidence = 0.0
        score = 0.0
        error_msg = None

        if not args.dry_run:
            try:
                ssh = create_ssh()
                try:
                    ctrl = GrubController(ssh)
                    ctrl.apply_via_grub_reboot(params)
                finally:
                    ssh.close()

                evaluator = build_evaluator(args.evaluator, args.duration)
                try:
                    summary = evaluator.get_capability_vector_with_repeats(
                        repeats=max(1, args.repeats),
                        interval_sec=max(0, args.interval),
                        selected_metrics=selected_metrics,
                    )
                    metrics = summary["final_mean_vector"]
                    conf_obj = extract_confidence(summary)
                    metrics_confidence = conf_obj["per_metric"]
                    overall_confidence = conf_obj["overall"]
                finally:
                    evaluator.close()

                score = compute_score(
                    metrics,
                    baseline_vec,
                    selected_metrics=selected_metrics,
                    metric_directions=metric_directions,
                )
                print(f"[Trial {trial_idx}] score={score:.6f}, confidence={overall_confidence:.4f}")
            except Exception as e:
                status = "failed"
                error_msg = str(e)
                print(f"[Trial {trial_idx}] failed: {e}")

        record = {
            "record_type": "trial",
            "run_id": run_id,
            "timestamp": start_ts,
            "trial": trial_idx,
            "status": status,
            "params": params,
            "cmdline_delta": cmdline_delta,
            "cmdline_delta_bytes": len(cmdline_delta),
            "cmdline_budget": int(args.cmdline_budget),
            "metrics": metrics,
            "metrics_confidence": metrics_confidence,
            "overall_confidence": overall_confidence,
            "selected_metrics": selected_metrics,
            "strategy_source": strategy,
            "usage_history_files": [str(path) for path in usage_history_paths],
            "recommend_file": str(recommend_path) if strategy == "llm" and recommendation_index else None,
            "importance_file": str(importance_path) if strategy == "importance" and importance_index else None,
            "sampling_trace": sampling_trace,
            "error": error_msg,
        }
        append_json_history(history_path, record)

        if status == "failed" and should_record_dangerous_combo(error_msg):
            dangerous_record = build_dangerous_combo_record(
                run_id=run_id,
                trial=trial_idx,
                params=params,
                error_msg=str(error_msg),
                cmdline_delta=cmdline_delta,
            )
            append_json_rows(dangerous_combos_path, [dangerous_record])
            print(f"[Trial {trial_idx}] dangerous combo recorded -> {dangerous_combos_path}")

        if status == "failed" and is_fatal_sampling_error(error_msg):
            fatal_record = build_fatal_error_record(
                run_id=run_id,
                trial=trial_idx,
                params=params,
                error_msg=str(error_msg),
                cmdline_delta=cmdline_delta,
            )
            append_json_rows(fatal_errors_path, [fatal_record])
            print(f"[Trial {trial_idx}] fatal sampling error recorded -> {fatal_errors_path}")
        if status == "failed" and should_stop_sampling_run(error_msg):
            print(f"[Trial {trial_idx}] stop-worthy failure encountered, stopping remaining trials.")
            break

        for name in params.keys():
            key = normalize_boot_name(name)
            if key:
                usage_counts[key] = usage_counts.get(key, 0) + 1

        if status == "success" and score > best_score:
            best_score = score
            best_record = record
            print(f"[Trial {trial_idx}] new best score={best_score:.6f}")

    if args.dry_run:
        print("Dry-run complete. Samples appended to history.")
        return

    if best_record:
        print("=== Best Sparse Boot Config ===")
        print(f"best_score={best_score:.6f}")
        print(json.dumps(best_record, indent=2, ensure_ascii=False))
    else:
        print("No successful trials. Check history for errors.")


if __name__ == "__main__":
    main()
