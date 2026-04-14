"""Evaluation and scoring functions for boot sparse sampling."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .sampler_config import LEGACY_METRIC_DIRECTIONS, build_evaluator, normalize_boot_name


def compute_score(
    metrics: Dict[str, Any],
    baseline: Dict[str, Any],
    selected_metrics: Optional[List[str]] = None,
    metric_directions: Optional[Dict[str, str]] = None,
) -> float:
    """Compute optimization score comparing metrics against baseline."""
    eps = 1e-9
    directions = metric_directions or LEGACY_METRIC_DIRECTIONS
    keys = selected_metrics or list(directions.keys())
    parts: List[float] = []

    for key in keys:
        direction = directions.get(key)
        if direction is None:
            continue
        m = metrics.get(key)
        b = baseline.get(key)
        if m is None or b is None:
            continue
        m = float(m)
        b = float(b)
        if direction == "higher":
            parts.append(m / max(b, eps))
        else:
            parts.append(max(b, eps) / max(m, eps))

    if not parts:
        return 0.0
    return sum(parts) / len(parts)


def extract_confidence(summary: Dict[str, Any]) -> Dict[str, Any]:
    """Extract confidence metrics from evaluation summary."""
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


def run_warmup_measurement(
    *,
    evaluator_name: str,
    duration: int,
    repeats: int,
    interval: int,
    selected_metrics: Optional[List[str]],
) -> None:
    """Run warmup measurement before formal trials."""
    print(
        f"[Warmup] starting warmup measurement "
        f"(repeats={max(1, int(repeats))}, duration={max(1, int(duration))}s, interval={max(0, int(interval))}s)"
    )
    evaluator = build_evaluator(evaluator_name, duration)
    try:
        summary = evaluator.get_capability_vector_with_repeats(
            repeats=max(1, int(repeats)),
            interval_sec=max(0, int(interval)),
            selected_metrics=selected_metrics,
        )
    finally:
        evaluator.close()

    mean_vector = summary.get("final_mean_vector", {}) if isinstance(summary, dict) else {}
    confidence = extract_confidence(summary if isinstance(summary, dict) else {})
    print(
        "[Warmup] finished. "
        f"overall_confidence={confidence.get('overall', 0.0):.4f}, "
        f"mean_vector={json.dumps(mean_vector, ensure_ascii=False)}"
    )


def _load_baseline_from_file(path: Path, metric_directions: Dict[str, str]) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """Load baseline metrics and confidence from JSON file."""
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


def should_record_dangerous_combo(error_msg: Optional[str]) -> bool:
    """Check if error indicates a dangerous parameter combination."""
    if not error_msg:
        return False
    error_lower = str(error_msg).lower()
    dangerous_keywords = ["boot", "reboot", "kernel", "panic", "hang", "freeze", "timeout"]
    return any(kw in error_lower for kw in dangerous_keywords)


def is_fatal_sampling_error(error_msg: Optional[str]) -> bool:
    """Check if error is fatal and should stop further trials."""
    if not error_msg:
        return False
    error_lower = str(error_msg).lower()
    fatal_keywords = ["permission denied", "authentication", "ssh", "connection"]
    return any(kw in error_lower for kw in fatal_keywords)


def should_stop_sampling_run(error_msg: Optional[str]) -> bool:
    """Stop the current run on infrastructure failures or dangerous reboot outcomes."""
    return should_record_dangerous_combo(error_msg) or is_fatal_sampling_error(error_msg)


def build_fatal_error_record(
    run_id: str,
    trial: int,
    params: Dict[str, Any],
    error_msg: str,
    cmdline_delta: str,
) -> Dict[str, Any]:
    """Build fatal error record for logging."""
    return {
        "record_type": "fatal_error",
        "run_id": run_id,
        "timestamp": datetime.now().isoformat(),
        "trial": trial,
        "params": params,
        "cmdline_delta": cmdline_delta,
        "error": error_msg,
    }


def build_dangerous_combo_record(
    run_id: str,
    trial: int,
    params: Dict[str, Any],
    error_msg: str,
    cmdline_delta: str,
) -> Dict[str, Any]:
    """Build dangerous combo record for logging."""
    return {
        "record_type": "dangerous_combo",
        "run_id": run_id,
        "timestamp": datetime.now().isoformat(),
        "trial": trial,
        "params": params,
        "cmdline_delta": cmdline_delta,
        "error": error_msg,
    }
