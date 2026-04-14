"""Data loading utilities for boot sparse sampling."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .sampler_config import normalize_boot_name


def save_json(path: Path, data: Any):
    """Save data to JSON file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)


def append_json_history(path: Path, row: Dict[str, Any]):
    """Append a single row to JSON history file."""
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


def append_json_rows(path: Path, rows: List[Dict[str, Any]]):
    """Append multiple rows to JSON history file."""
    if not rows:
        return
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

    data.extend([row for row in rows if isinstance(row, dict)])
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)


def load_json_history(path: Path) -> List[Dict[str, Any]]:
    """Load JSON history file."""
    if not path.exists() or path.stat().st_size == 0:
        return []
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, list):
            return [x for x in data if isinstance(x, dict)]
    except Exception:
        pass
    return []


def load_json_histories(paths: List[Path]) -> List[Dict[str, Any]]:
    """Load and merge multiple JSON history files."""
    rows: List[Dict[str, Any]] = []
    for path in paths:
        rows.extend(load_json_history(path))
    return rows


def parse_csv_paths(raw: str) -> List[str]:
    """Parse comma-separated paths string."""
    return [part.strip() for part in str(raw or "").split(",") if part.strip()]


def normalize_sampling_strategy(strategy: str) -> str:
    """Normalize sampling strategy name."""
    strategy_name = str(strategy or "random").strip().lower()
    if strategy_name in {"random", "llm", "importance"}:
        return strategy_name
    return "random"


def resolve_strategy_history_path(project_root: Path, strategy: str, explicit_history: Optional[str]) -> Path:
    """Resolve history file path for given strategy."""
    if explicit_history:
        return (project_root / explicit_history).resolve()

    strategy_name = normalize_sampling_strategy(strategy)
    return (project_root / f"data/experiments/boot_sparse/history.{strategy_name}.json").resolve()


def resolve_usage_history_paths(project_root: Path, raw_paths: str, primary_history: Path) -> List[Path]:
    """Resolve usage history file paths."""
    _ = project_root  # Reserved for future use
    explicit = parse_csv_paths(raw_paths)
    if explicit:
        return [(project_root / path).resolve() for path in explicit]
    return [primary_history]


def build_param_usage_counts(history_rows: List[Dict[str, Any]]) -> Dict[str, int]:
    """Build parameter usage counts from history rows."""
    counts: Dict[str, int] = {}
    for row in history_rows:
        params = row.get("params")
        if not isinstance(params, dict):
            continue
        for name in params.keys():
            key = normalize_boot_name(name)
            if not key:
                continue
            counts[key] = counts.get(key, 0) + 1
    return counts


def load_boot_space(path: Path) -> List[Dict[str, Any]]:
    """Load boot optimization space from JSON file."""
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
    if not isinstance(data, list):
        raise ValueError(f"boot optimization space must be list, got {type(data)}")
    return data


def load_recommendation_index(path: Path) -> Dict[str, Dict[str, Any]]:
    """Load LLM recommendation index from JSON file."""
    if not path.exists() or path.stat().st_size == 0:
        return {}

    with open(path, "r", encoding="utf-8") as f:
        raw = json.load(f)

    if isinstance(raw, dict):
        items = raw.get("items", [])
    elif isinstance(raw, list):
        items = raw
    else:
        return {}

    index: Dict[str, Dict[str, Any]] = {}
    for item in items:
        if not isinstance(item, dict):
            continue
        recommendation = item.get("llm_recommendation")
        if not isinstance(recommendation, dict):
            continue

        name = normalize_boot_name(item.get("name") or recommendation.get("name") or "")
        if not name:
            continue
        index[name] = recommendation

    return index


def normalize_scalar(value: Any) -> Any:
    """Normalize scalar value for JSON serialization."""
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value
    if isinstance(value, str):
        try:
            return int(value)
        except ValueError:
            pass
        try:
            return float(value)
        except ValueError:
            pass
    return value


def load_importance_index(path: Path) -> Dict[str, Any]:
    """Load importance index from JSON file."""
    if not path.exists() or path.stat().st_size == 0:
        return {"parameter_scores": {}, "bad_parameter_scores": {}, "enum_value_scores": {}, "bad_enum_value_scores": {}}

    with open(path, "r", encoding="utf-8") as f:
        raw = json.load(f)

    metrics = raw.get("metrics") if isinstance(raw, dict) else None
    if not isinstance(metrics, dict):
        return {"parameter_scores": {}, "bad_parameter_scores": {}, "enum_value_scores": {}, "bad_enum_value_scores": {}}

    parameter_scores: Dict[str, float] = {}
    bad_parameter_scores: Dict[str, float] = {}
    enum_value_scores: Dict[Tuple[str, str], float] = {}
    bad_enum_value_scores: Dict[Tuple[str, str], float] = {}

    def add_param_score(target: Dict[str, float], name: Any, score: Any):
        normalized_name = normalize_boot_name(name)
        if not normalized_name:
            return
        try:
            score_value = float(score)
        except Exception:
            return
        target[normalized_name] = target.get(normalized_name, 0.0) + max(0.0, score_value)

    def add_enum_score(target: Dict[Tuple[str, str], float], name: Any, value: Any, score: Any):
        normalized_name = normalize_boot_name(name)
        if not normalized_name:
            return
        try:
            score_value = float(score)
        except Exception:
            return
        key = (normalized_name, json.dumps(normalize_scalar(value), ensure_ascii=False, sort_keys=True))
        target[key] = target.get(key, 0.0) + max(0.0, score_value)

    for metric_report in metrics.values():
        if not isinstance(metric_report, dict):
            continue

        regression = metric_report.get("regression")
        if isinstance(regression, dict):
            for row in regression.get("top_parameter_importance", []):
                if isinstance(row, dict):
                    add_param_score(parameter_scores, row.get("name"), row.get("importance"))
            for row in regression.get("top_enum_value_importance", []):
                if isinstance(row, dict):
                    add_enum_score(enum_value_scores, row.get("name"), row.get("value"), row.get("importance"))

        bad_report = metric_report.get("bad_config_detection")
        if isinstance(bad_report, dict) and bad_report.get("enabled"):
            for row in bad_report.get("top_bad_parameters", []):
                if isinstance(row, dict):
                    add_param_score(bad_parameter_scores, row.get("name"), row.get("importance"))
            for row in bad_report.get("top_bad_enum_values", []):
                if isinstance(row, dict):
                    add_enum_score(bad_enum_value_scores, row.get("name"), row.get("value"), row.get("importance"))

    def normalize_score_map(values: Dict[Any, float]) -> Dict[Any, float]:
        if not values:
            return {}
        max_value = max(values.values())
        if max_value <= 0:
            return {key: 0.0 for key in values}
        return {key: value / max_value for key, value in values.items()}

    return {
        "parameter_scores": normalize_score_map(parameter_scores),
        "bad_parameter_scores": normalize_score_map(bad_parameter_scores),
        "enum_value_scores": normalize_score_map(enum_value_scores),
        "bad_enum_value_scores": normalize_score_map(bad_enum_value_scores),
    }
