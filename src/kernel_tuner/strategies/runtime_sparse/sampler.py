from __future__ import annotations

import argparse
import json
import math
import random
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from ...actuators.startup_injector import StartupRuntimeInjector
from ...core.evaluation.micro_capabilities import MICRO_METRIC_DIRECTIONS, MicroSystemCapabilities
from ...core.evaluation.os_capabilities import OSSystemCapabilities
from ...remote.loadconfig import load_remote_config, resolve_remote_settings
from ...remote.ssh_manager import SSHManager


LEGACY_METRIC_DIRECTIONS = {
    "syscall_ops_sec": "higher",
    "ctx_switch_ops_sec": "higher",
    "page_fault_ops_sec": "higher",
    "mmap_ops_sec": "higher",
    "sched_contention_sec": "lower",
    "tcp_loopback_p99_usec": "lower",
    "vfs_shm_p99_ns": "lower",
}


def resolve_metric_directions(evaluator: str) -> Dict[str, str]:
    if str(evaluator).strip().lower() == "micro":
        return dict(MICRO_METRIC_DIRECTIONS)
    return dict(LEGACY_METRIC_DIRECTIONS)


def build_evaluator(evaluator: str, duration: int):
    if str(evaluator).strip().lower() == "micro":
        return MicroSystemCapabilities(duration_per_test=max(1, int(duration)))
    return OSSystemCapabilities(duration_per_test=max(1, int(duration)))


def create_ssh() -> SSHManager:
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


def load_json(path: Path) -> Any:
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def save_json(path: Path, data: Any):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)


def append_json_history(path: Path, row: Dict[str, Any]):
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists() and path.stat().st_size > 0:
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            if not isinstance(data, list):
                data = []
        except Exception:
            data = []
    else:
        data = []

    data.append(row)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)


def parse_selected_metrics(raw: str) -> Optional[List[str]]:
    text = (raw or "").strip()
    if not text:
        return None
    metrics = [x.strip() for x in text.split(",") if x.strip()]
    return metrics if metrics else None


def parse_boot_params(raw: str) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    text = (raw or "").strip()
    if not text:
        return out

    for token in text.split():
        token = token.strip()
        if not token:
            continue
        if "=" in token:
            key, value = token.split("=", 1)
            out[key.strip()] = value.strip()
        else:
            out[token] = None
    return out


def normalize_scalar(value: Any) -> Any:
    if value is None:
        return None
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value
    text = str(value).strip()
    low = text.lower()
    if low in {"1", "true", "yes", "on", "enable", "enabled"}:
        return True
    if low in {"0", "false", "no", "off", "disable", "disabled"}:
        return False
    try:
        if "." in text:
            return float(text)
        return int(text)
    except Exception:
        return text


def _sample_integer_from_range(search: Dict[str, Any], rng: random.Random) -> Optional[int]:
    value_range = search.get("range") or {}
    low = value_range.get("min")
    high = value_range.get("max")
    step = value_range.get("step") or 1

    if not isinstance(low, (int, float)) or not isinstance(high, (int, float)):
        return None

    low_i = int(low)
    high_i = int(high)
    step_i = max(1, int(step))
    if high_i < low_i:
        low_i, high_i = high_i, low_i

    dist = str(search.get("distribution") or "uniform").lower()
    if dist == "log_uniform" and low_i > 0 and high_i > 0:
        log_low = math.log(low_i)
        log_high = math.log(high_i)
        val = int(round(math.exp(rng.uniform(log_low, log_high))))
    elif dist == "power_of_two" and low_i > 0:
        vals = []
        v = 1
        while v < low_i:
            v <<= 1
        while v <= high_i:
            vals.append(v)
            v <<= 1
        val = rng.choice(vals) if vals else low_i
    else:
        count = ((high_i - low_i) // step_i) + 1
        idx = rng.randint(0, max(0, count - 1))
        val = low_i + idx * step_i

    if step_i > 1:
        val = low_i + ((val - low_i) // step_i) * step_i
    return max(low_i, min(high_i, val))


def sample_one_value(item: Dict[str, Any], rng: random.Random) -> Any:
    search = item.get("search_space") or {}
    vtype = str(search.get("variable_type", "")).lower()

    options = search.get("options") if isinstance(search.get("options"), list) else None
    if options:
        return rng.choice(options)

    if vtype in {"boolean", "bool"}:
        return rng.choice([0, 1])

    if vtype == "integer":
        sampled = _sample_integer_from_range(search, rng)
        if sampled is not None:
            return sampled

    default_value = search.get("default", item.get("value", item.get("value_sample")))
    return default_value


def build_runtime_space(
    *,
    sysctl_space: List[Dict[str, Any]],
    sysfs_space: List[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    merged: List[Dict[str, Any]] = []

    for item in sysctl_space:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or "").strip()
        if not name:
            continue
        cloned = dict(item)
        cloned["name"] = name
        cloned["param_type"] = "sysctl"
        merged.append(cloned)

    for item in sysfs_space:
        if not isinstance(item, dict):
            continue
        path = str(item.get("path") or "").strip()
        if not path:
            continue
        cloned = dict(item)
        cloned["name"] = path
        cloned["param_type"] = "sysfs"
        merged.append(cloned)

    return merged


def compute_score(
    metrics: Dict[str, Any],
    baseline: Dict[str, Any],
    directions: Dict[str, str],
    selected_metrics: Optional[List[str]] = None,
) -> float:
    eps = 1e-9
    keys = selected_metrics or list(directions.keys())
    parts = []
    for key in keys:
        direction = directions.get(key)
        m = metrics.get(key)
        b = baseline.get(key)
        if direction not in {"higher", "lower"}:
            continue
        if m is None or b is None:
            continue
        try:
            m = float(m)
            b = float(b)
        except Exception:
            continue

        if direction == "higher":
            parts.append(m / max(b, eps))
        else:
            parts.append(max(b, eps) / max(m, eps))

    if not parts:
        return 0.0
    return sum(parts) / len(parts)


def extract_confidence(summary: Dict[str, Any]) -> Dict[str, Any]:
    stats = summary.get("metrics_stats", {}) if isinstance(summary, dict) else {}
    if not isinstance(stats, dict):
        stats = {}

    per_metric: Dict[str, float] = {}
    vals: List[float] = []
    for metric, item in stats.items():
        if not isinstance(item, dict):
            continue
        c = item.get("confidence")
        try:
            cv = float(c)
        except Exception:
            continue
        cv = max(0.0, min(1.0, cv))
        per_metric[metric] = cv
        vals.append(cv)

    overall = sum(vals) / len(vals) if vals else 0.0
    return {"overall": overall, "per_metric": per_metric}


def run_warmup_benchmark(
    *,
    evaluator_name: str,
    warmup_minutes: int,
    duration: int,
    interval_sec: int,
    selected_metrics: Optional[List[str]],
) -> None:
    minutes = max(0, int(warmup_minutes))
    if minutes <= 0:
        return

    budget_sec = minutes * 60
    start_ts = time.time()
    run_idx = 0
    print(f"[Warmup] start warmup benchmark for {minutes} min (no history recording).")

    while True:
        elapsed = int(time.time() - start_ts)
        if elapsed >= budget_sec:
            break

        run_idx += 1
        print(f"[Warmup] run={run_idx}, elapsed={elapsed}s/{budget_sec}s")

        evaluator = build_evaluator(evaluator_name, duration)
        try:
            summary = evaluator.get_capability_vector_with_repeats(
                repeats=1,
                interval_sec=max(0, int(interval_sec)),
                selected_metrics=selected_metrics,
            )
            conf = extract_confidence(summary)
            print(
                f"[Warmup] done run={run_idx}, confidence={float(conf.get('overall', 0.0)):.4f}"
            )
        finally:
            evaluator.close()

    print("[Warmup] completed.")


def _load_baseline_from_file(path: Path, metric_directions: Dict[str, str]) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)

    if isinstance(data, list):
        if len(data) >= 2 and isinstance(data[0], dict) and isinstance(data[1], dict):
            vec = data[0]
            stats = data[1]
            conf = extract_confidence({"metrics_stats": stats})
            return vec, conf
        raise ValueError(f"baseline list format unsupported: expected [mean_vector, metrics_stats], got len={len(data)}")

    if not isinstance(data, dict):
        raise ValueError(f"baseline file must be object or [mean_vector, metrics_stats], got {type(data)}")

    vec = data.get("final_mean_vector")
    if not isinstance(vec, dict):
        scalar_like = {
            k: v
            for k, v in data.items()
            if isinstance(v, (int, float)) and k in metric_directions
        }
        if not scalar_like:
            raise ValueError("baseline file missing 'final_mean_vector' and metric scalar fields")
        vec = scalar_like

    stats = data.get("metrics_stats")
    conf = {"overall": 0.0, "per_metric": {}}
    if isinstance(stats, dict):
        conf = extract_confidence({"metrics_stats": stats})
    return vec, conf


def filter_available_params(ssh: SSHManager, merged_space: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    kept: List[Dict[str, Any]] = []
    for item in merged_space:
        ptype = item.get("param_type")
        name = str(item.get("name") or "").strip()
        if not name:
            continue

        if ptype == "sysctl":
            res = ssh.exec(f"sysctl -n {name}")
            if res.rc == 0:
                kept.append(item)
            continue

        if ptype == "sysfs":
            res = ssh.exec(f"test -e {name}")
            if res.rc == 0:
                kept.append(item)
            continue

    return kept


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Runtime sparse sampling for sysctl/sysfs with benchmark evaluation")
    parser.add_argument(
        "--sysctl-space",
        default="data/LLM_process_paramter/llama-3.3-70b/select/sysctl_optimization_space.json",
        help="sysctl optimization space path",
    )
    parser.add_argument(
        "--sysfs-space",
        default="data/LLM_process_paramter/llama-3.3-70b/select/sysfs_optimization_space.json",
        help="sysfs optimization space path",
    )
    parser.add_argument(
        "--enable-sysfs",
        action="store_true",
        help="enable sysfs sampling/injection; default is disabled to run sysctl-only sampling",
    )
    parser.add_argument(
        "--runtime-space-out",
        default="data/experiments/runtime_sparse/runtime_space.json",
        help="output merged runtime space path for downstream importance analysis",
    )
    parser.add_argument(
        "--history",
        default="data/experiments/runtime_sparse/history.json",
        help="history json path",
    )
    parser.add_argument("--trials", type=int, default=50)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--duration", type=int, default=8)
    parser.add_argument("--interval", type=int, default=1)
    parser.add_argument(
        "--warmup-minutes",
        type=int,
        default=10,
        help="warmup benchmark minutes before sampling; warmup results are not recorded",
    )
    parser.add_argument(
        "--no-warmup",
        action="store_true",
        help="skip pre-sampling warmup",
    )
    parser.add_argument("--stabilization-sec", type=int, default=10)
    parser.add_argument(
        "--evaluator",
        type=str,
        default="micro",
        choices=["legacy", "micro"],
        help="evaluation suite",
    )
    parser.add_argument("--selected-metrics", type=str, default="", help="comma-separated metrics to evaluate")
    parser.add_argument(
        "--baseline-file",
        default="data/experiments/runtime_sparse/default.json",
        help="baseline summary path; if missing, measure and create automatically",
    )
    parser.add_argument(
        "--boot-params",
        type=str,
        default="",
        help="optional boot params to inject once before campaign, e.g. 'intel_pstate=disable nohz=off'",
    )
    parser.add_argument("--dry-run", action="store_true", help="sample only, do not apply/evaluate")
    return parser


def main(argv: Optional[List[str]] = None):
    parser = build_arg_parser()
    args = parser.parse_args(argv)

    project_root = Path(__file__).resolve().parents[4]
    rng = random.Random(args.seed)
    selected_metrics = parse_selected_metrics(args.selected_metrics)
    metric_directions = resolve_metric_directions(args.evaluator)

    sysctl_space_path = (project_root / args.sysctl_space).resolve()
    sysfs_space_path = (project_root / args.sysfs_space).resolve()
    merged_space_path = (project_root / args.runtime_space_out).resolve()
    history_path = (project_root / args.history).resolve()
    baseline_path = (project_root / args.baseline_file).resolve()

    sysctl_space = load_json(sysctl_space_path)
    sysfs_space = load_json(sysfs_space_path)
    if not isinstance(sysctl_space, list):
        raise ValueError(f"sysctl space must be list: {sysctl_space_path}")
    if not isinstance(sysfs_space, list):
        raise ValueError(f"sysfs space must be list: {sysfs_space_path}")

    if not args.enable_sysfs:
        sysfs_space = []
        print("[RuntimeSparse] sysfs sampling is disabled; running sysctl-only mode.")

    merged_space = build_runtime_space(sysctl_space=sysctl_space, sysfs_space=sysfs_space)
    ssh = create_ssh()
    try:
        merged_space = filter_available_params(ssh, merged_space)
    finally:
        ssh.close()

    save_json(merged_space_path, merged_space)
    print(f"Loaded runtime space: total={len(merged_space)} (saved merged space -> {merged_space_path})")

    if baseline_path.exists():
        baseline_vec, baseline_conf = _load_baseline_from_file(baseline_path, metric_directions)
        print(f"[Baseline] loaded from file: {baseline_path}")
    else:
        evaluator = build_evaluator(args.evaluator, args.duration)
        try:
            baseline_summary = evaluator.get_capability_vector_with_repeats(
                repeats=max(1, args.repeats),
                interval_sec=max(0, args.interval),
                selected_metrics=selected_metrics,
            )
        finally:
            evaluator.close()
        baseline_vec = baseline_summary.get("final_mean_vector", {})
        baseline_conf = extract_confidence(baseline_summary)
        save_json(baseline_path, [baseline_vec, baseline_summary.get("metrics_stats", {})])
        print(f"[Baseline] measured and saved to: {baseline_path}")

    boot_params = parse_boot_params(args.boot_params)
    if boot_params and not args.dry_run:
        ssh = create_ssh()
        try:
            injector = StartupRuntimeInjector(ssh, stabilization_sec=int(args.stabilization_sec))
            injector.apply_boot_params_and_wait(boot_params)
        finally:
            ssh.close()

    if (not args.dry_run) and (not args.no_warmup):
        run_warmup_benchmark(
            evaluator_name=args.evaluator,
            warmup_minutes=int(args.warmup_minutes),
            duration=int(args.duration),
            interval_sec=int(args.interval),
            selected_metrics=selected_metrics,
        )

    run_id = datetime.now().strftime("%Y%m%dT%H%M%S")
    best_score = float("-inf")
    best_record: Optional[Dict[str, Any]] = None

    for trial_idx in range(1, max(1, int(args.trials)) + 1):
        sysctl_params: Dict[str, Any] = {}
        sysfs_params: Dict[str, Any] = {}
        all_params: Dict[str, Any] = {}

        for item in merged_space:
            sampled_value = sample_one_value(item, rng)
            name = str(item.get("name") or "").strip()
            ptype = item.get("param_type")
            all_params[name] = sampled_value
            if ptype == "sysctl":
                sysctl_params[name] = sampled_value
            else:
                sysfs_params[name] = sampled_value

        start_ts = datetime.now().isoformat()
        status = "sampled" if args.dry_run else "success"
        metrics = None
        metrics_confidence = None
        overall_confidence = 0.0
        score = 0.0
        error_msg = None
        apply_errors: List[Dict[str, str]] = []

        if not args.dry_run:
            ssh = create_ssh()
            try:
                injector = StartupRuntimeInjector(ssh, stabilization_sec=int(args.stabilization_sec))
                raw_errors = injector.apply_runtime_params(sysctl_params=sysctl_params, sysfs_params=sysfs_params)
                apply_errors = [{"name": k, "error": v} for k, v in raw_errors]

                if int(args.stabilization_sec) > 0:
                    time_wait = int(args.stabilization_sec)
                    print(f"[Trial {trial_idx}] runtime params applied, waiting {time_wait}s...")
                    time.sleep(time_wait)
            finally:
                ssh.close()

            evaluator = build_evaluator(args.evaluator, args.duration)
            try:
                summary = evaluator.get_capability_vector_with_repeats(
                    repeats=max(1, args.repeats),
                    interval_sec=max(0, args.interval),
                    selected_metrics=selected_metrics,
                )
                metrics = summary.get("final_mean_vector", {})
                conf = extract_confidence(summary)
                metrics_confidence = conf.get("per_metric")
                overall_confidence = float(conf.get("overall", 0.0))
            except Exception as e:
                status = "failed"
                error_msg = str(e)
            finally:
                evaluator.close()

            if status == "success":
                score = compute_score(metrics or {}, baseline_vec, metric_directions, selected_metrics)

        record = {
            "record_type": "trial",
            "run_id": run_id,
            "timestamp": start_ts,
            "trial": trial_idx,
            "status": status,
            "params": all_params,
            "param_counts": {
                "sysctl": len(sysctl_params),
                "sysfs": len(sysfs_params),
                "total": len(all_params),
            },
            "metrics": metrics,
            "metrics_confidence": metrics_confidence,
            "overall_confidence": overall_confidence,
            "selected_metrics": selected_metrics,
            "evaluator": args.evaluator,
            "baseline_file": str(baseline_path),
            "runtime_space": str(merged_space_path),
            "boot_params": boot_params or None,
            "apply_errors": apply_errors,
            "error": error_msg,
        }
        append_json_history(history_path, record)

        if status == "success" and score > best_score:
            best_score = score
            best_record = record

        print(
            f"[Trial {trial_idx}] status={status}, score={score:.6f}, "
            f"apply_errors={len(apply_errors)}, confidence={overall_confidence:.4f}"
        )

    if args.dry_run:
        print("Dry-run complete.")
        return

    if best_record:
        print("=== Best Runtime Config ===")
        print(f"best_score={best_score:.6f}")
        print(json.dumps(best_record, indent=2, ensure_ascii=False))
    else:
        print("No successful runtime trial found. Check history for errors.")


if __name__ == "__main__":
    main()
