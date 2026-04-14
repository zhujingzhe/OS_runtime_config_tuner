from __future__ import annotations

import argparse
import json
import math
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
from sklearn.ensemble import RandomForestClassifier, RandomForestRegressor

from ...core.evaluation.micro_capabilities import MICRO_METRIC_DIRECTIONS


EPS = 1e-9
MIN_RELATIVE_SCALE = 0.05
DEFAULT_TOP_K = 30

LEGACY_METRIC_DIRECTIONS = {
    "syscall_ops_sec": "higher",
    "ctx_switch_ops_sec": "higher",
    "page_fault_ops_sec": "higher",
    "mmap_ops_sec": "higher",
    "sched_contention_sec": "lower",
    "tcp_loopback_p99_usec": "lower",
    "vfs_shm_p99_ns": "lower",
}


def resolve_metric_directions(metric_set: str) -> Dict[str, str]:
    name = str(metric_set or "legacy").strip().lower()
    if name == "micro":
        return dict(MICRO_METRIC_DIRECTIONS)
    return dict(LEGACY_METRIC_DIRECTIONS)


def load_json(path: Path) -> Any:
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def parse_csv_paths(raw: str) -> List[str]:
    return [part.strip() for part in str(raw or "").split(",") if part.strip()]


def save_json(path: Path, data: Any):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)


def normalize_boot_name(name: Any) -> str:
    text = str(name or "").strip()
    if text.endswith("="):
        return text[:-1]
    return text


def try_numeric(value: Any) -> Optional[float]:
    if value is None:
        return None
    if isinstance(value, bool):
        return 1.0 if value else 0.0
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).strip().lower()
    if text in {"1", "true", "yes", "on", "enable", "enabled"}:
        return 1.0
    if text in {"0", "false", "no", "off", "disable", "disabled"}:
        return 0.0
    try:
        return float(text)
    except Exception:
        return None


def normalize_discrete_value(value: Any) -> str:
    if value is None:
        return "__none__"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        if float(value).is_integer():
            return str(int(value))
        return str(float(value))
    return str(value).strip().lower()


def clamp_confidence(value: Any, fallback: float = 1.0) -> float:
    try:
        v = float(value)
    except Exception:
        v = fallback
    return max(0.05, min(1.0, v))


def weighted_mean(values: np.ndarray, weights: np.ndarray) -> float:
    total = float(np.sum(weights))
    if total <= 0:
        return float(np.mean(values)) if len(values) else 0.0
    return float(np.sum(values * weights) / total)


def weighted_regression_score(y_true: np.ndarray, y_pred: np.ndarray, weights: np.ndarray) -> float:
    if len(y_true) == 0:
        return 0.0
    mean_y = weighted_mean(y_true, weights)
    ss_res = float(np.sum(weights * np.square(y_true - y_pred)))
    ss_tot = float(np.sum(weights * np.square(y_true - mean_y)))
    if ss_tot <= EPS:
        return 0.0
    return 1.0 - (ss_res / ss_tot)


def weighted_accuracy(y_true: np.ndarray, y_pred: np.ndarray, weights: np.ndarray) -> float:
    if len(y_true) == 0:
        return 0.0
    total = float(np.sum(weights))
    if total <= 0:
        return float(np.mean(y_true == y_pred))
    return float(np.sum(weights * (y_true == y_pred)) / total)


def load_space_index(space_path: Path) -> Dict[str, Dict[str, Any]]:
    data = load_json(space_path)
    if not isinstance(data, list):
        return {}
    out: Dict[str, Dict[str, Any]] = {}
    for item in data:
        if not isinstance(item, dict):
            continue
        name = normalize_boot_name(item.get("name", ""))
        if name:
            out[name] = item
    return out


def load_baseline(baseline_path: Path, metric_directions: Dict[str, str]) -> Dict[str, Dict[str, float]]:
    data = load_json(baseline_path)
    if not isinstance(data, list) or len(data) < 2:
        raise ValueError("baseline file must be [mean_vector, metrics_stats]")

    mean_vector = data[0] if isinstance(data[0], dict) else {}
    stats = data[1] if isinstance(data[1], dict) else {}

    baseline: Dict[str, Dict[str, float]] = {}
    for metric, direction in metric_directions.items():
        if metric not in mean_vector:
            raise ValueError(f"baseline missing metric {metric}")
        metric_stats = stats.get(metric, {}) if isinstance(stats.get(metric), dict) else {}
        mean_value = float(mean_vector[metric])
        ci_half_width = float(metric_stats.get("ci95_half_width", 0.0) or 0.0)
        rel_scale = ci_half_width / max(abs(mean_value), EPS)
        baseline[metric] = {
            "direction": direction,
            "mean": mean_value,
            "std": float(metric_stats.get("std", 0.0) or 0.0),
            "ci95_lower": float(metric_stats.get("ci95_lower", mean_value) or mean_value),
            "ci95_upper": float(metric_stats.get("ci95_upper", mean_value) or mean_value),
            "ci95_half_width": ci_half_width,
            "confidence": clamp_confidence(metric_stats.get("confidence"), fallback=1.0),
            "relative_scale": max(MIN_RELATIVE_SCALE, rel_scale),
        }
    return baseline


def load_trial_rows(history_path: Path, strategy_source: Optional[str] = None) -> List[Dict[str, Any]]:
    data = load_json(history_path)
    if not isinstance(data, list):
        return []

    rows: List[Dict[str, Any]] = []
    for row in data:
        if not isinstance(row, dict):
            continue
        if row.get("record_type") not in {None, "trial"}:
            continue
        if row.get("status") != "success":
            continue

        params_raw = row.get("params")
        metrics = row.get("metrics")
        if not isinstance(params_raw, dict) or not isinstance(metrics, dict):
            continue

        params: Dict[str, Any] = {}
        for name, value in params_raw.items():
            key = normalize_boot_name(name)
            if key:
                params[key] = value

        if not params:
            continue

        rows.append(
            {
                "params": params,
                "metrics": metrics,
                "metrics_confidence": row.get("metrics_confidence") if isinstance(row.get("metrics_confidence"), dict) else {},
                "overall_confidence": row.get("overall_confidence"),
                "strategy_source": str(row.get("strategy_source") or strategy_source or "unknown"),
                "history_path": str(history_path),
            }
        )
    return rows


def load_trial_rows_from_paths(history_paths: List[Path]) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    for path in history_paths:
        if not path.exists() or path.stat().st_size == 0:
            continue
        guessed_source = path.stem.split("history.")[-1] if "history." in path.stem else path.stem
        if guessed_source == "history":
            guessed_source = "legacy_mixed"
        rows.extend(load_trial_rows(path, strategy_source=guessed_source))
    return rows


def make_baseline_anchor(baseline: Dict[str, Dict[str, float]]) -> Dict[str, Any]:
    return {
        "params": {},
        "metrics": {metric: meta["mean"] for metric, meta in baseline.items()},
        "metrics_confidence": {metric: meta["confidence"] for metric, meta in baseline.items()},
        "overall_confidence": float(np.mean([meta["confidence"] for meta in baseline.values()])),
        "is_baseline_anchor": True,
    }


def compute_relative_improvement(metric_name: str, value: float, baseline: Dict[str, Dict[str, float]]) -> float:
    meta = baseline[metric_name]
    mean_value = meta["mean"]
    if meta["direction"] == "higher":
        return math.log((value + EPS) / (mean_value + EPS))
    return math.log((mean_value + EPS) / (value + EPS))


def meta_scale(metric_name: str, baseline: Dict[str, Dict[str, float]]) -> float:
    return max(MIN_RELATIVE_SCALE, float(baseline[metric_name].get("relative_scale", MIN_RELATIVE_SCALE)))


def compute_standardized_improvement(metric_name: str, value: float, baseline: Dict[str, Dict[str, float]]) -> float:
    rel = compute_relative_improvement(metric_name, value, baseline)
    return rel / meta_scale(metric_name, baseline)


def classify_against_baseline(metric_name: str, value: float, baseline: Dict[str, Dict[str, float]]) -> str:
    meta = baseline[metric_name]
    low = meta["ci95_lower"]
    high = meta["ci95_upper"]
    if meta["direction"] == "higher":
        if value < low:
            return "bad"
        if value > high:
            return "good"
        return "neutral"

    if value > high:
        return "bad"
    if value < low:
        return "good"
    return "neutral"


def collect_param_observations(rows: List[Dict[str, Any]]) -> Dict[str, List[Any]]:
    observed: Dict[str, List[Any]] = defaultdict(list)
    for row in rows:
        for name, value in row.get("params", {}).items():
            observed[name].append(value)
    return observed


def infer_param_specs(
    rows: List[Dict[str, Any]],
    space_index: Dict[str, Dict[str, Any]],
    *,
    max_categorical_values: int,
    min_category_support: int,
) -> List[Dict[str, Any]]:
    observed = collect_param_observations(rows)
    specs: List[Dict[str, Any]] = []

    for name in sorted(observed.keys()):
        values = observed[name]
        item = space_index.get(name, {})
        item_type = str(item.get("type") or ((item.get("search_space") or {}).get("variable_type") or "")).lower()
        discrete_counts = Counter(normalize_discrete_value(v) for v in values)
        numeric_values = [try_numeric(v) for v in values]
        numeric_values = [v for v in numeric_values if v is not None]

        spec: Dict[str, Any] = {
            "name": name,
            "type": item_type,
            "kind": "active_only",
            "categories": [],
        }

        if item_type == "flag":
            specs.append(spec)
            continue

        if item_type in {"enum", "boolean", "bool"}:
            categories = [
                value
                for value, count in discrete_counts.most_common(max_categorical_values)
                if count >= min_category_support
            ]
            if categories:
                spec["kind"] = "discrete"
                spec["categories"] = categories
            specs.append(spec)
            continue

        if item_type in {"integer", "number", "float"} and numeric_values:
            spec["kind"] = "numeric"
            specs.append(spec)
            continue

        if 0 < len(discrete_counts) <= max_categorical_values:
            categories = [
                value
                for value, count in discrete_counts.most_common(max_categorical_values)
                if count >= min_category_support
            ]
            if categories:
                spec["kind"] = "discrete"
                spec["categories"] = categories
                specs.append(spec)
                continue

        if numeric_values and len(numeric_values) >= max(3, len(values) // 2):
            spec["kind"] = "numeric"

        specs.append(spec)

    return specs


def build_feature_defs(param_specs: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    feature_defs: List[Dict[str, Any]] = []
    for spec in param_specs:
        name = spec["name"]
        feature_defs.append(
            {
                "name": f"{name}::__active",
                "param": name,
                "component": "active",
                "value": None,
            }
        )
        if spec["kind"] == "numeric":
            feature_defs.append(
                {
                    "name": f"{name}::__value_num",
                    "param": name,
                    "component": "value",
                    "value": None,
                }
            )
        elif spec["kind"] == "discrete":
            for category in spec["categories"]:
                feature_defs.append(
                    {
                        "name": f"{name}::__value__{category}",
                        "param": name,
                        "component": "value",
                        "value": category,
                    }
                )
    return feature_defs


def build_feature_matrix(rows: List[Dict[str, Any]], feature_defs: List[Dict[str, Any]]) -> np.ndarray:
    X = np.zeros((len(rows), len(feature_defs)), dtype=float)
    feature_lookup = {feature["name"]: idx for idx, feature in enumerate(feature_defs)}

    for row_idx, row in enumerate(rows):
        params = row.get("params", {})
        for name, value in params.items():
            active_idx = feature_lookup.get(f"{name}::__active")
            if active_idx is not None:
                X[row_idx, active_idx] = 1.0

            numeric_idx = feature_lookup.get(f"{name}::__value_num")
            if numeric_idx is not None:
                numeric_value = try_numeric(value)
                X[row_idx, numeric_idx] = 0.0 if numeric_value is None else numeric_value

            discrete_idx = feature_lookup.get(f"{name}::__value__{normalize_discrete_value(value)}")
            if discrete_idx is not None:
                X[row_idx, discrete_idx] = 1.0

    return X


def build_metric_targets(
    rows: List[Dict[str, Any]],
    metric_name: str,
    baseline: Dict[str, Dict[str, float]],
) -> Tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    raw_values = np.zeros((len(rows),), dtype=float)
    relative = np.zeros((len(rows),), dtype=float)
    standardized = np.zeros((len(rows),), dtype=float)
    bad_flags = np.zeros((len(rows),), dtype=int)
    good_flags = np.zeros((len(rows),), dtype=int)
    weights = np.ones((len(rows),), dtype=float)

    for idx, row in enumerate(rows):
        metric_value = float(row["metrics"][metric_name])
        raw_values[idx] = metric_value
        relative[idx] = compute_relative_improvement(metric_name, metric_value, baseline)
        standardized[idx] = compute_standardized_improvement(metric_name, metric_value, baseline)
        label = classify_against_baseline(metric_name, metric_value, baseline)
        bad_flags[idx] = 1 if label == "bad" else 0
        good_flags[idx] = 1 if label == "good" else 0

        metric_conf = clamp_confidence((row.get("metrics_confidence") or {}).get(metric_name), fallback=1.0)
        overall_conf = clamp_confidence(row.get("overall_confidence"), fallback=metric_conf)
        weights[idx] = max(0.1, metric_conf * overall_conf)

    return raw_values, relative, standardized, bad_flags, good_flags, weights


def top_feature_indices(importances: np.ndarray, max_features: int) -> List[int]:
    positive = [idx for idx, value in enumerate(importances) if float(value) > 0.0]
    if not positive:
        positive = list(range(len(importances)))
    positive.sort(key=lambda idx: float(importances[idx]), reverse=True)
    return positive[: max(1, min(max_features, len(positive)))]


def estimate_selected_permutation_importance(
    model: Any,
    X: np.ndarray,
    y: np.ndarray,
    *,
    feature_indices: List[int],
    task: str,
    weights: np.ndarray,
    repeats: int,
    seed: int,
) -> Dict[int, float]:
    if X.size == 0 or not feature_indices:
        return {}

    rng = np.random.default_rng(seed)
    X_work = X.copy()
    if task == "regression":
        base_pred = model.predict(X_work)
        base_score = weighted_regression_score(y, base_pred, weights)
    else:
        base_pred = model.predict(X_work)
        base_score = weighted_accuracy(y, base_pred, weights)

    importance_map: Dict[int, float] = {}
    row_indices = np.arange(X_work.shape[0])

    for feature_idx in feature_indices:
        original = X_work[:, feature_idx].copy()
        drops: List[float] = []
        for _ in range(max(1, repeats)):
            X_work[:, feature_idx] = original[rng.permutation(row_indices)]
            pred = model.predict(X_work)
            if task == "regression":
                score = weighted_regression_score(y, pred, weights)
            else:
                score = weighted_accuracy(y, pred, weights)
            drops.append(base_score - score)
        X_work[:, feature_idx] = original
        importance_map[feature_idx] = float(np.mean(drops))

    return importance_map


def summarize_parameter_importance(
    rows: List[Dict[str, Any]],
    param_specs: List[Dict[str, Any]],
    feature_defs: List[Dict[str, Any]],
    importance_map: Dict[int, float],
    space_index: Dict[str, Dict[str, Any]],
    raw_values: np.ndarray,
    relative: np.ndarray,
    standardized: np.ndarray,
    bad_flags: np.ndarray,
    good_flags: np.ndarray,
) -> List[Dict[str, Any]]:
    by_param: Dict[str, Dict[str, Any]] = {}
    for spec in param_specs:
        by_param[spec["name"]] = {
            "name": spec["name"],
            "importance": 0.0,
            "active_importance": 0.0,
            "value_importance": 0.0,
        }

    for idx, feature in enumerate(feature_defs):
        param = feature["param"]
        value = float(importance_map.get(idx, 0.0))
        row = by_param[param]
        row["importance"] += value
        if feature["component"] == "active":
            row["active_importance"] += value
        else:
            row["value_importance"] += value

    for row in by_param.values():
        name = row["name"]
        indices = [i for i, sample in enumerate(rows) if name in sample.get("params", {})]
        item = space_index.get(name, {})
        search_space = item.get("search_space") if isinstance(item.get("search_space"), dict) else {}
        row.update(
            {
                "sample_count": len(indices),
                "mean_metric": float(np.mean(raw_values[indices])) if indices else None,
                "mean_relative_improvement": float(np.mean(relative[indices])) if indices else None,
                "mean_standardized_improvement": float(np.mean(standardized[indices])) if indices else None,
                "bad_rate": float(np.mean(bad_flags[indices])) if indices else None,
                "good_rate": float(np.mean(good_flags[indices])) if indices else None,
                "category": item.get("category"),
                "risk": item.get("risk"),
                "type": item.get("type"),
                "default_value": item.get("default_value"),
                "recommended_value": item.get("recommended_value"),
                "needs_search_confirmation": search_space.get("needs_search_confirmation"),
            }
        )

    out = list(by_param.values())
    out.sort(key=lambda entry: entry["importance"], reverse=True)
    return out


def summarize_enum_value_importance(
    rows: List[Dict[str, Any]],
    feature_defs: List[Dict[str, Any]],
    importance_map: Dict[int, float],
    space_index: Dict[str, Dict[str, Any]],
    raw_values: np.ndarray,
    relative: np.ndarray,
    standardized: np.ndarray,
    bad_flags: np.ndarray,
    good_flags: np.ndarray,
) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    for idx, feature in enumerate(feature_defs):
        if feature["component"] != "value" or feature["value"] is None:
            continue
        name = feature["param"]
        value_key = feature["value"]
        indices = [
            row_idx
            for row_idx, row in enumerate(rows)
            if normalize_discrete_value((row.get("params") or {}).get(name)) == value_key
        ]
        if not indices:
            continue
        item = space_index.get(name, {})
        out.append(
            {
                "name": name,
                "value": value_key,
                "importance": float(importance_map.get(idx, 0.0)),
                "sample_count": len(indices),
                "mean_metric": float(np.mean(raw_values[indices])),
                "mean_relative_improvement": float(np.mean(relative[indices])),
                "mean_standardized_improvement": float(np.mean(standardized[indices])),
                "bad_rate": float(np.mean(bad_flags[indices])),
                "good_rate": float(np.mean(good_flags[indices])),
                "category": item.get("category"),
                "risk": item.get("risk"),
                "type": item.get("type"),
            }
        )

    out.sort(key=lambda entry: entry["importance"], reverse=True)
    return out


def build_grouped_value_stats(
    rows: List[Dict[str, Any]],
    param_specs: List[Dict[str, Any]],
    raw_values: np.ndarray,
    relative: np.ndarray,
    standardized: np.ndarray,
    bad_flags: np.ndarray,
    good_flags: np.ndarray,
) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    for spec in param_specs:
        if spec["kind"] != "discrete":
            continue
        name = spec["name"]
        for category in spec["categories"]:
            indices = [
                idx
                for idx, row in enumerate(rows)
                if normalize_discrete_value((row.get("params") or {}).get(name)) == category
            ]
            if not indices:
                continue
            out.append(
                {
                    "name": name,
                    "value": category,
                    "sample_count": len(indices),
                    "mean_metric": float(np.mean(raw_values[indices])),
                    "mean_relative_improvement": float(np.mean(relative[indices])),
                    "mean_standardized_improvement": float(np.mean(standardized[indices])),
                    "bad_rate": float(np.mean(bad_flags[indices])),
                    "good_rate": float(np.mean(good_flags[indices])),
                }
            )
    out.sort(key=lambda entry: (entry["name"], -entry["sample_count"], entry["value"]))
    return out


def build_metric_report(
    metric_name: str,
    rows: List[Dict[str, Any]],
    X: np.ndarray,
    param_specs: List[Dict[str, Any]],
    feature_defs: List[Dict[str, Any]],
    space_index: Dict[str, Dict[str, Any]],
    baseline: Dict[str, Dict[str, float]],
    *,
    top_k: int,
    trees: int,
    seed: int,
    max_depth: int,
    min_samples_leaf: int,
    max_features: str,
    permutation_repeats: int,
    max_permutation_features: int,
) -> Dict[str, Any]:
    raw_values, relative, standardized, bad_flags, good_flags, weights = build_metric_targets(rows, metric_name, baseline)

    reg_model = RandomForestRegressor(
        n_estimators=max(100, int(trees)),
        random_state=int(seed),
        n_jobs=-1,
        oob_score=True,
        max_depth=max(2, int(max_depth)),
        min_samples_leaf=max(1, int(min_samples_leaf)),
        max_features=max_features,
    )
    reg_model.fit(X, standardized, sample_weight=weights)
    reg_feature_indices = top_feature_indices(reg_model.feature_importances_, max_permutation_features)
    reg_importance_map = estimate_selected_permutation_importance(
        reg_model,
        X,
        standardized,
        feature_indices=reg_feature_indices,
        task="regression",
        weights=weights,
        repeats=permutation_repeats,
        seed=seed,
    )

    parameter_importance = summarize_parameter_importance(
        rows,
        param_specs,
        feature_defs,
        reg_importance_map,
        space_index,
        raw_values,
        relative,
        standardized,
        bad_flags,
        good_flags,
    )
    parameter_importance = [row for row in parameter_importance if row["importance"] > 0.0]
    enum_value_importance = summarize_enum_value_importance(
        rows,
        feature_defs,
        reg_importance_map,
        space_index,
        raw_values,
        relative,
        standardized,
        bad_flags,
        good_flags,
    )
    enum_value_importance = [row for row in enum_value_importance if row["importance"] > 0.0]
    grouped_value_stats = build_grouped_value_stats(
        rows,
        param_specs,
        raw_values,
        relative,
        standardized,
        bad_flags,
        good_flags,
    )

    class_balance = {
        "bad": int(np.sum(bad_flags)),
        "non_bad": int(len(bad_flags) - np.sum(bad_flags)),
    }
    if class_balance["bad"] > 0 and class_balance["non_bad"] > 0:
        clf = RandomForestClassifier(
            n_estimators=max(100, int(trees)),
            random_state=int(seed),
            n_jobs=-1,
            oob_score=True,
            max_depth=max(2, int(max_depth)),
            min_samples_leaf=max(1, int(min_samples_leaf)),
            max_features=max_features,
            class_weight="balanced_subsample",
        )
        clf.fit(X, bad_flags, sample_weight=weights)
        clf_feature_indices = top_feature_indices(clf.feature_importances_, max_permutation_features)
        clf_importance_map = estimate_selected_permutation_importance(
            clf,
            X,
            bad_flags,
            feature_indices=clf_feature_indices,
            task="classification",
            weights=weights,
            repeats=permutation_repeats,
            seed=seed + 97,
        )
        bad_report = {
            "enabled": True,
            "oob_score": float(clf.oob_score_),
            "class_balance": class_balance,
            "top_bad_parameters": [
                row
                for row in summarize_parameter_importance(
                    rows,
                    param_specs,
                    feature_defs,
                    clf_importance_map,
                    space_index,
                    raw_values,
                    relative,
                    standardized,
                    bad_flags,
                    good_flags,
                )
                if row["importance"] > 0.0
            ][:top_k],
            "top_bad_enum_values": [
                row
                for row in summarize_enum_value_importance(
                    rows,
                    feature_defs,
                    clf_importance_map,
                    space_index,
                    raw_values,
                    relative,
                    standardized,
                    bad_flags,
                    good_flags,
                )
                if row["importance"] > 0.0
            ][:top_k],
        }
    else:
        bad_report = {
            "enabled": False,
            "reason": "not enough class diversity for bad/non_bad classification",
            "class_balance": class_balance,
            "top_bad_parameters": [],
            "top_bad_enum_values": [],
        }

    return {
        "direction": baseline[metric_name]["direction"],
        "baseline": baseline[metric_name],
        "regression": {
            "target": "standardized_log_relative_improvement",
            "oob_score": float(reg_model.oob_score_),
            "num_samples": int(X.shape[0]),
            "num_features": int(X.shape[1]),
            "num_permutation_features": len(reg_feature_indices),
            "top_parameter_importance": parameter_importance[:top_k],
            "top_enum_value_importance": enum_value_importance[:top_k],
        },
        "bad_config_detection": bad_report,
        "grouped_value_stats": grouped_value_stats,
    }


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Analyze sparse boot history with per-metric baseline-aware forests")
    parser.add_argument(
        "--history-files",
        default="data/experiments/boot_sparse/history.random.json,data/experiments/boot_sparse/history.llm.json,data/experiments/boot_sparse/history.importance.json",
        help="comma-separated history json paths; existing files will be merged for analysis",
    )
    parser.add_argument(
        "--history",
        default="data/experiments/boot_sparse/history.json",
        help="fallback single history json path when no split history files exist",
    )
    parser.add_argument(
        "--space",
        default="data/LLM_process_paramter/llama-3.3-70b/select/boot_optimization_space.json",
        help="boot optimization space json path",
    )
    parser.add_argument(
        "--baseline-file",
        default="data/experiments/default/default.json",
        help="baseline summary path",
    )
    parser.add_argument(
        "--output",
        default="data/experiments/boot_sparse/importance_report.json",
        help="importance report output path",
    )
    parser.add_argument(
        "--metric-set",
        default="legacy",
        choices=["legacy", "micro"],
        help="metric direction set used by baseline/history",
    )
    parser.add_argument("--top-k", type=int, default=DEFAULT_TOP_K)
    parser.add_argument("--trees", type=int, default=300)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--max-depth", type=int, default=8)
    parser.add_argument("--min-samples-leaf", type=int, default=5)
    parser.add_argument("--max-features", type=str, default="sqrt")
    parser.add_argument("--permutation-repeats", type=int, default=5)
    parser.add_argument("--max-permutation-features", type=int, default=128)
    parser.add_argument("--max-categorical-values", type=int, default=8)
    parser.add_argument("--min-category-support", type=int, default=4)
    return parser


def main(argv: List[str] | None = None):
    parser = build_arg_parser()
    args = parser.parse_args(argv)
    metric_directions = resolve_metric_directions(args.metric_set)


    project_root = Path(__file__).resolve().parents[4]
    space_path = (project_root / args.space).resolve()
    baseline_path = (project_root / args.baseline_file).resolve()
    output_path = (project_root / args.output).resolve()

    candidate_history_paths = [
        (project_root / raw_path).resolve()
        for raw_path in parse_csv_paths(args.history_files)
    ]
    existing_history_paths = [path for path in candidate_history_paths if path.exists() and path.stat().st_size > 0]
    if existing_history_paths:
        history_paths = list(existing_history_paths)
        fallback_history_path = (project_root / args.history).resolve()
        if fallback_history_path.exists() and fallback_history_path.stat().st_size > 0 and fallback_history_path not in history_paths:
            history_paths.append(fallback_history_path)
    else:
        history_paths = [((project_root / args.history).resolve())]

    raw_rows = load_trial_rows_from_paths(history_paths)
    if len(raw_rows) < 10:
        raise RuntimeError(f"not enough successful trial rows for importance analysis: {len(raw_rows)}")

    baseline = load_baseline(baseline_path, metric_directions)
    space_index = load_space_index(space_path)

    rows = list(raw_rows)
    rows.append(make_baseline_anchor(baseline))

    param_specs = infer_param_specs(
        raw_rows,
        space_index,
        max_categorical_values=max(2, int(args.max_categorical_values)),
        min_category_support=max(1, int(args.min_category_support)),
    )
    feature_defs = build_feature_defs(param_specs)
    X = build_feature_matrix(rows, feature_defs)
    if X.shape[1] == 0:
        raise RuntimeError("no usable features after parameter encoding")

    metrics_report = {}
    for metric_name in metric_directions:
        metrics_report[metric_name] = build_metric_report(
            metric_name,
            rows,
            X,
            param_specs,
            feature_defs,
            space_index,
            baseline,
            top_k=max(1, int(args.top_k)),
            trees=max(100, int(args.trees)),
            seed=int(args.seed),
            max_depth=max(2, int(args.max_depth)),
            min_samples_leaf=max(1, int(args.min_samples_leaf)),
            max_features=args.max_features,
            permutation_repeats=max(1, int(args.permutation_repeats)),
            max_permutation_features=max(8, int(args.max_permutation_features)),
        )

    report = {
        "history_path": str(history_paths[0]) if len(history_paths) == 1 else None,
        "history_paths": [str(path) for path in history_paths],
        "space_path": str(space_path),
        "baseline_path": str(baseline_path),
        "num_success_trials": len(raw_rows),
        "num_rows_with_anchor": len(rows),
        "num_params": len(param_specs),
        "num_features": len(feature_defs),
        "strategy_source_counts": dict(Counter(str(row.get("strategy_source") or "unknown") for row in raw_rows)),
        "config": {
            "model": "RandomForestRegressor + RandomForestClassifier",
            "metric_set": args.metric_set,
            "n_estimators": max(100, int(args.trees)),
            "max_depth": max(2, int(args.max_depth)),
            "min_samples_leaf": max(1, int(args.min_samples_leaf)),
            "max_features": args.max_features,
            "permutation_repeats": max(1, int(args.permutation_repeats)),
            "max_permutation_features": max(8, int(args.max_permutation_features)),
            "max_categorical_values": max(2, int(args.max_categorical_values)),
            "min_category_support": max(1, int(args.min_category_support)),
            "baseline_standardization": "log-relative improvement scaled by baseline relative ci95 half-width",
        },
        "metrics": metrics_report,
    }

    save_json(output_path, report)
    print(json.dumps(report, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
