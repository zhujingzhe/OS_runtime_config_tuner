#!/usr/bin/env python3
import argparse
import json
import random
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

current_dir = Path(__file__).resolve().parent
project_root = current_dir.parent
src_path = project_root / "src"
sys.path.append(str(src_path))

from kernel_tuner.remote.loadconfig import load_remote_config, resolve_remote_settings
from kernel_tuner.remote.ssh_manager import SSHManager
from kernel_tuner.actuators.grub_controller import GrubController
from kernel_tuner.core.evaluation.os_capabilities import OSSystemCapabilities


def load_boot_space(path: Path) -> List[Dict[str, Any]]:
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
    if not isinstance(data, list):
        raise ValueError(f"boot optimization space must be list, got {type(data)}")
    return data


def is_valid_boot_name(name: str) -> bool:
    if not name or not isinstance(name, str):
        return False
    if any(ch in name for ch in ["<", ">", " ", "\t", "\n"]):
        return False
    if name.endswith("="):
        return False
    return True


def sample_one_value(item: Dict[str, Any], rng: random.Random) -> Optional[Any]:
    search = item.get("search_space") or {}
    vtype = str(search.get("variable_type", "")).lower()

    if vtype in {"boolean", "bool"}:
        opts = search.get("options")
        if isinstance(opts, list) and opts:
            return rng.choice(opts)
        return rng.choice([True, False])

    if vtype == "enum":
        opts = search.get("options") or []
        return rng.choice(opts) if isinstance(opts, list) and opts else None

    if vtype == "integer":
        r = search.get("range") or {}
        low = r.get("min")
        high = r.get("max")
        step = r.get("step") or 1
        if isinstance(low, (int, float)) and isinstance(high, (int, float)):
            low_i = int(low)
            high_i = int(high)
            step_i = max(1, int(step))
            if high_i < low_i:
                low_i, high_i = high_i, low_i
            candidates = list(range(low_i, high_i + 1, step_i))
            return rng.choice(candidates) if candidates else low_i
        return None

    if vtype == "string":
        opts = search.get("options")
        if isinstance(opts, list) and opts:
            return rng.choice(opts)
        return item.get("recommended_value")

    return item.get("recommended_value")


def to_boot_params(sampled_items: List[Dict[str, Any]], rng: random.Random) -> Dict[str, Any]:
    params: Dict[str, Any] = {}

    for item in sampled_items:
        name = item.get("name")
        if not is_valid_boot_name(name):
            continue

        ptype = str(item.get("type", "")).lower()
        value = sample_one_value(item, rng)

        if ptype == "flag":
            enabled = bool(value)
            examples = ((item.get("cmdline_syntax") or {}).get("examples") or [])
            neg_example = None
            if isinstance(examples, list):
                for ex in examples:
                    exs = str(ex).strip()
                    if exs.startswith("no") and exs != name:
                        neg_example = exs
                        break

            if enabled:
                params[name] = None
            else:
                if neg_example:
                    params[neg_example] = None
            continue

        if value is None:
            continue

        params[name] = value

    return params


def sample_candidate(
    space: List[Dict[str, Any]],
    rng: random.Random,
    min_params: int,
    max_params: int,
) -> Dict[str, Any]:
    valid_space = [x for x in space if is_valid_boot_name(x.get("name", ""))]
    if not valid_space:
        return {}

    upper = min(max_params, len(valid_space))
    lower = max(1, min(min_params, upper))
    k = rng.randint(lower, upper)
    sampled = rng.sample(valid_space, k)
    return to_boot_params(sampled, rng)


def compute_score(metrics: Dict[str, float], baseline: Dict[str, float]) -> float:
    eps = 1e-9

    def ratio_up(key: str) -> float:
        m = metrics.get(key)
        b = baseline.get(key)
        if m is None or b is None:
            return 1.0
        return float(m) / max(float(b), eps)

    def ratio_down(key: str) -> float:
        m = metrics.get(key)
        b = baseline.get(key)
        if m is None or b is None:
            return 1.0
        return max(float(b), eps) / max(float(m), eps)

    parts = [
        ratio_up("syscall_ops_sec"),
        ratio_up("ctx_switch_ops_sec"),
        ratio_up("page_fault_ops_sec"),
        ratio_up("mmap_ops_sec"),
        ratio_down("sched_contention_sec"),
        ratio_down("tcp_loopback_p99_usec"),
        ratio_down("vfs_shm_p99_ns"),
    ]
    return sum(parts) / len(parts)


def extract_confidence(summary: Dict[str, Any]) -> Dict[str, Any]:
    stats = summary.get("metrics_stats", {}) if isinstance(summary, dict) else {}
    if not isinstance(stats, dict):
        stats = {}

    per_metric: Dict[str, float] = {}
    vals: List[float] = []
    for metric, s in stats.items():
        if not isinstance(s, dict):
            continue
        c = s.get("confidence")
        try:
            cv = float(c)
        except Exception:
            continue
        cv = max(0.0, min(1.0, cv))
        per_metric[metric] = cv
        vals.append(cv)

    overall = sum(vals) / len(vals) if vals else 0.0
    return {"overall": overall, "per_metric": per_metric}


def save_json(path: Path, data: Any):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=4, ensure_ascii=False)


def append_jsonl(path: Path, row: Dict[str, Any]):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")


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


def main():
    parser = argparse.ArgumentParser(description="Boot parameter tuning loop")
    parser.add_argument(
        "--space",
        default="data/LLM_process_paramter/llama-3.3-70b/select/boot_optimization_space.json",
        help="boot optimization space json path",
    )
    parser.add_argument("--trials", type=int, default=10)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--min-params", type=int, default=3)
    parser.add_argument("--max-params", type=int, default=12)
    parser.add_argument("--repeats", type=int, default=12, help="repeats for each capability eval")
    parser.add_argument("--duration", type=int, default=8, help="duration per sub-test in seconds")
    parser.add_argument("--interval", type=int, default=1)
    parser.add_argument(
        "--history",
        default="data/experiments/boot_tuning_history.jsonl",
        help="jsonl history path",
    )
    parser.add_argument(
        "--best-out",
        default="data/experiments/boot_tuning_best.json",
        help="best result json path",
    )
    parser.add_argument("--setup", action="store_true", help="prepare one-shot grub env and exit")
    args = parser.parse_args()

    rng = random.Random(args.seed)
    space_path = (project_root / args.space).resolve()
    history_path = (project_root / args.history).resolve()
    best_out_path = (project_root / args.best_out).resolve()

    space = load_boot_space(space_path)
    print(f"Loaded boot space: {len(space)} items from {space_path}")

    if args.setup:
        ssh = create_ssh()
        try:
            ctrl = GrubController(ssh)
            ctrl.setup_one_shot_boot_env()
            print("[Setup] one-shot grub env prepared")
        finally:
            ssh.close()
        return

    print("[Baseline] measuring current capability vector...")
    baseline_eval = OSSystemCapabilities(duration_per_test=args.duration)
    try:
        baseline_summary = baseline_eval.get_capability_vector_with_repeats(
            repeats=max(1, args.repeats),
            interval_sec=max(0, args.interval),
        )
    finally:
        baseline_eval.close()

    baseline_vec = baseline_summary["final_mean_vector"]
    baseline_conf = extract_confidence(baseline_summary)
    print("[Baseline]", json.dumps(baseline_vec, ensure_ascii=False))

    best_score = float("-inf")
    best_record = None

    for trial_idx in range(1, args.trials + 1):
        params = sample_candidate(
            space,
            rng,
            min_params=max(1, args.min_params),
            max_params=max(1, args.max_params),
        )
        if not params:
            print(f"[Trial {trial_idx}] empty params, skip")
            continue

        print(f"[Trial {trial_idx}] applying {len(params)} boot params")
        start_ts = datetime.now().isoformat()
        status = "success"
        metrics = None
        metrics_confidence = None
        overall_confidence = 0.0
        score = 0.0
        error_msg = None

        try:
            ssh = create_ssh()
            try:
                ctrl = GrubController(ssh)
                ctrl.apply_via_grub_reboot(params)
            finally:
                ssh.close()

            evaluator = OSSystemCapabilities(duration_per_test=args.duration)
            try:
                summary = evaluator.get_capability_vector_with_repeats(
                    repeats=max(1, args.repeats),
                    interval_sec=max(0, args.interval),
                )
                metrics = summary["final_mean_vector"]
                conf_obj = extract_confidence(summary)
                metrics_confidence = conf_obj["per_metric"]
                overall_confidence = conf_obj["overall"]
            finally:
                evaluator.close()

            score = compute_score(metrics, baseline_vec)
            print(f"[Trial {trial_idx}] score={score:.6f}, confidence={overall_confidence:.4f}")
        except Exception as e:
            status = "failed"
            error_msg = str(e)
            print(f"[Trial {trial_idx}] failed: {e}")

        record = {
            "timestamp": start_ts,
            "trial": trial_idx,
            "status": status,
            "score": score,
            "params": params,
            "metrics": metrics,
            "metrics_confidence": metrics_confidence,
            "overall_confidence": overall_confidence,
            "baseline": baseline_vec,
            "baseline_overall_confidence": baseline_conf["overall"],
            "baseline_metrics_confidence": baseline_conf["per_metric"],
            "error": error_msg,
        }
        append_jsonl(history_path, record)

        if status == "success" and score > best_score:
            best_score = score
            best_record = record
            save_json(best_out_path, best_record)
            print(f"[Trial {trial_idx}] new best score={best_score:.6f}")

    if best_record:
        print("=== Best Boot Config ===")
        print(json.dumps(best_record, indent=2, ensure_ascii=False))
    else:
        print("No successful trials. Check history for errors.")


if __name__ == "__main__":
    main()
