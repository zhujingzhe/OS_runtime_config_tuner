"""Core sampling logic for boot sparse sampling."""

from __future__ import annotations

import json
import math
import random
from typing import Any, Dict, List, Optional, Tuple

from ...utils.search_space_overrides import apply_boot_search_override
from .sampler_config import (
    BOOT_RUNTIME_SEARCH_CONTROLS,
    normalize_boot_name,
    is_blacklisted_sampled_value,
)
from .sampler_data import (
    normalize_sampling_strategy,
    normalize_scalar,
)


def is_valid_boot_name(name: str) -> bool:
    """Check if boot parameter name is valid."""
    if not name or not isinstance(name, str):
        return False
    normalized = normalize_boot_name(name)
    if not normalized:
        return False
    if any(ch in normalized for ch in ["<", ">", " ", "\t", "\n"]):
        return False
    return True


def _search_space_has_non_default_choice(item: Dict[str, Any]) -> bool:
    """Check if search space has non-default choices."""
    default_value = item.get("default_value")
    if default_value is None:
        return False

    search = item.get("search_space") or {}
    vtype = str(search.get("variable_type", "")).lower()
    options = search.get("options")

    if isinstance(options, list) and options:
        return any(normalize_scalar(opt) != normalize_scalar(default_value) for opt in options)

    if vtype in {"boolean", "bool"}:
        return True

    if vtype == "integer":
        value_range = search.get("range") or {}
        low = value_range.get("min")
        high = value_range.get("max")
        if isinstance(low, (int, float)) and isinstance(high, (int, float)):
            low_i = int(low)
            high_i = int(high)
            if high_i < low_i:
                low_i, high_i = high_i, low_i
            default_norm = normalize_scalar(default_value)
            return low_i != high_i or default_norm != low_i

    return False


def parse_selected_metrics(raw: str) -> Optional[List[str]]:
    """Parse comma-separated metrics string."""
    text = (raw or "").strip()
    if not text:
        return None
    metrics = [x.strip() for x in text.split(",") if x.strip()]
    return metrics if metrics else None


def normalize_scalar(value: Any) -> Any:
    """Normalize scalar value for comparison."""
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
        return low


def clamp01(value: Any, default: float = 0.0) -> float:
    """Clamp value to [0, 1] range."""
    try:
        parsed = float(value)
    except Exception:
        parsed = default
    return max(0.0, min(1.0, parsed))


def apply_runtime_search_controls(item: Dict[str, Any]) -> Dict[str, Any]:
    """Apply runtime search control overrides."""
    normalized_name = normalize_boot_name(item.get("name") or item.get("path") or "")
    control = BOOT_RUNTIME_SEARCH_CONTROLS.get(normalized_name)
    cloned = dict(item)

    if control:
        search_space = dict(cloned.get("search_space") or {})
        value_range = dict(search_space.get("range") or {})
        max_limit = control.get("max")

        if isinstance(max_limit, (int, float)) and isinstance(value_range.get("max"), (int, float)):
            value_range["max"] = min(int(value_range.get("max")), int(max_limit))
            if isinstance(value_range.get("min"), (int, float)) and int(value_range["min"]) > int(value_range["max"]):
                value_range["min"] = int(value_range["max"])
            search_space["range"] = value_range

        cloned["search_space"] = search_space

    return apply_boot_search_override(cloned)


def _recommendation_action_multiplier(recommendation: Optional[Dict[str, Any]], avoid_penalty: float) -> float:
    """Calculate weight multiplier based on recommendation action."""
    if not isinstance(recommendation, dict):
        return 1.0

    action = str(recommendation.get("recommended_action") or "neutral").strip().lower()
    priority = clamp01(recommendation.get("priority"), default=0.5)
    penalty = max(0.0, float(avoid_penalty))

    if action == "prefer":
        return 1.0 + priority
    if action == "avoid":
        return max(0.05, 1.0 - penalty * (0.5 + 0.5 * priority))
    return 1.0 + 0.25 * priority


def _apply_strategy_param_weight(
    base_weight: float,
    strategy: str,
    recommendation: Optional[Dict[str, Any]],
    recommend_avoid_penalty: float,
    importance_index: Optional[Dict[str, Any]],
    param_name: str,
    importance_bad_penalty: float,
) -> float:
    """Apply strategy-specific parameter weighting."""
    weight = base_weight
    strategy_name = normalize_sampling_strategy(strategy)

    if strategy_name == "llm" and isinstance(recommendation, dict):
        prior_weight = _recommendation_action_multiplier(recommendation, recommend_avoid_penalty)
        return max(1e-12, weight * prior_weight)

    if strategy_name == "importance" and isinstance(importance_index, dict):
        positive_scores = importance_index.get("parameter_scores", {}) if isinstance(importance_index.get("parameter_scores", {}), dict) else {}
        bad_scores = importance_index.get("bad_parameter_scores", {}) if isinstance(importance_index.get("bad_parameter_scores", {}), dict) else {}
        positive = clamp01(positive_scores.get(param_name), default=0.0)
        bad = clamp01(bad_scores.get(param_name), default=0.0)
        importance_weight = max(0.05, 1.0 + positive - max(0.0, float(importance_bad_penalty)) * bad)
        return max(1e-12, weight * importance_weight)

    return weight


def _weighted_choice(values: List[Any], weights: List[float], rng: random.Random) -> Any:
    """Weighted random choice from values."""
    if not values:
        return None
    if len(values) == 1:
        return values[0]

    safe_weights = [max(1e-12, float(weight)) for weight in weights]
    total = sum(safe_weights)
    if total <= 0:
        return rng.choice(values)

    point = rng.uniform(0.0, total)
    running = 0.0
    for value, weight in zip(values, safe_weights):
        running += weight
        if running >= point:
            return value
    return values[-1]


def _coerce_recommended_value_for_type(vtype: str, value: Any) -> Any:
    """Coerce recommended value to correct type."""
    if value is None:
        return None

    if vtype in {"boolean", "bool"}:
        normalized = normalize_scalar(value)
        if isinstance(normalized, bool):
            return normalized
        if isinstance(normalized, (int, float)):
            return bool(normalized)
        return None

    if vtype == "integer":
        normalized = normalize_scalar(value)
        if isinstance(normalized, bool):
            return int(normalized)
        if isinstance(normalized, (int, float)):
            return int(normalized)
        return None

    return value


def _recommendation_prior_values(item: Dict[str, Any], recommendation: Optional[Dict[str, Any]]) -> List[Tuple[Any, float]]:
    """Extract recommendation prior values."""
    if not isinstance(recommendation, dict):
        return []

    search = item.get("search_space") or {}
    vtype = str(search.get("variable_type", "")).lower()
    raw_priors = recommendation.get("value_priors")
    if not isinstance(raw_priors, list):
        return []

    out: List[Tuple[Any, float]] = []
    seen: Dict[str, int] = {}
    for entry in raw_priors:
        if not isinstance(entry, dict) or "value" not in entry:
            continue
        coerced = _coerce_recommended_value_for_type(vtype, entry.get("value"))
        if coerced is None and vtype != "string":
            continue
        key = json.dumps(coerced, ensure_ascii=False, sort_keys=True)
        if key in seen:
            continue
        seen[key] = 1
        out.append((coerced, clamp01(entry.get("weight"), default=0.5)))

    return out


def _importance_prior_values(item: Dict[str, Any], importance_index: Optional[Dict[str, Any]]) -> List[Tuple[Any, float]]:
    """Extract importance prior values."""
    if not isinstance(importance_index, dict):
        return []

    name = normalize_boot_name(item.get("name") or "")
    if not name:
        return []

    positive_scores = importance_index.get("enum_value_scores", {}) if isinstance(importance_index.get("enum_value_scores", {}), dict) else {}
    bad_scores = importance_index.get("bad_enum_value_scores", {}) if isinstance(importance_index.get("bad_enum_value_scores", {}), dict) else {}

    merged: List[Tuple[Any, float]] = []
    seen: Dict[str, int] = {}
    for (value_name, raw_value), pos_score in positive_scores.items():
        if value_name != name:
            continue
        bad_score = clamp01(bad_scores.get((value_name, raw_value)), default=0.0)
        net_score = max(0.0, clamp01(pos_score, default=0.0) - 0.5 * bad_score)
        if net_score <= 0.0:
            continue
        decoded_value = json.loads(raw_value)
        key = json.dumps(decoded_value, ensure_ascii=False, sort_keys=True)
        if key in seen:
            continue
        seen[key] = 1
        merged.append((decoded_value, net_score))

    merged.sort(key=lambda item: item[1], reverse=True)
    return merged[:6]


def _sample_value_for_strategy(
    item: Dict[str, Any],
    rng: random.Random,
    strategy: str,
    recommendation: Optional[Dict[str, Any]],
    importance_index: Optional[Dict[str, Any]],
) -> Tuple[Optional[Any], str]:
    """Sample a value based on strategy and priors."""
    search = item.get("search_space") or {}
    vtype = str(search.get("variable_type", "")).lower()
    strategy_name = normalize_sampling_strategy(strategy)

    priors: List[Tuple[Any, float]] = []
    prior_source = "search_space_random"
    if strategy_name == "llm":
        priors = _recommendation_prior_values(item, recommendation)
        prior_source = "recommend_prior"
    elif strategy_name == "importance":
        priors = _importance_prior_values(item, importance_index)
        prior_source = "importance_prior"

    if not priors:
        return sample_one_value(item, rng), "search_space_random"

    if vtype in {"boolean", "bool", "enum", "string"}:
        options = search.get("options") if isinstance(search.get("options"), list) else []
        if not options and vtype in {"boolean", "bool"}:
            options = [False, True]
        candidate_values: List[Any] = []
        candidate_weights: List[float] = []
        seen: Dict[str, int] = {}

        def add_candidate(value: Any, weight: float):
            key = json.dumps(value, ensure_ascii=False, sort_keys=True)
            if key in seen:
                idx = seen[key]
                candidate_weights[idx] += weight
                return
            seen[key] = len(candidate_values)
            candidate_values.append(value)
            candidate_weights.append(weight)

        for option in options:
            add_candidate(option, 1.0)

        for value, prior_weight in priors:
            add_candidate(value, 1.0 + 4.0 * clamp01(prior_weight, default=0.5))

        if candidate_values:
            chosen = _weighted_choice(candidate_values, candidate_weights, rng)
            prior_values = {json.dumps(value, ensure_ascii=False, sort_keys=True) for value, _ in priors}
            chosen_key = json.dumps(chosen, ensure_ascii=False, sort_keys=True)
            return chosen, prior_source if chosen_key in prior_values else "search_space_random"

    if vtype == "integer":
        if rng.random() < 0.8:
            chosen = _weighted_choice([value for value, _ in priors], [max(1e-6, weight) for _, weight in priors], rng)
            return chosen, prior_source
        return sample_one_value(item, rng), "search_space_random"

    return sample_one_value(item, rng), "search_space_random"


def _build_param_trace(
    strategy: str,
    item: Dict[str, Any],
    recommendation: Optional[Dict[str, Any]],
    importance_index: Optional[Dict[str, Any]],
    sampled_value: Any,
    value_source: str,
) -> Dict[str, Any]:
    """Build trace metadata for sampled parameter."""
    name = normalize_boot_name(item.get("name") or "")
    strategy_name = normalize_sampling_strategy(strategy)
    pos_scores = importance_index.get("parameter_scores", {}) if isinstance((importance_index or {}).get("parameter_scores", {}), dict) else {}
    bad_scores = importance_index.get("bad_parameter_scores", {}) if isinstance((importance_index or {}).get("bad_parameter_scores", {}), dict) else {}
    recommendation_present = strategy_name == "llm" and isinstance(recommendation, dict)
    importance_present = strategy_name == "importance" and (
        clamp01(pos_scores.get(name), default=0.0) > 0.0 or clamp01(bad_scores.get(name), default=0.0) > 0.0
    )
    trace: Dict[str, Any] = {
        "name": name,
        "sampled_value": sampled_value,
        "selection_sources": ["history_balance"],
        "value_source": value_source,
        "recommend_param_prior_applied": recommendation_present,
        "importance_param_prior_applied": importance_present,
    }

    if recommendation_present:
        action = str(recommendation.get("recommended_action") or "neutral").strip().lower()
        if action == "prefer":
            trace["selection_sources"].append("llm_recommend_prefer")
        elif action == "avoid":
            trace["selection_sources"].append("llm_recommend_avoid_penalized")
        else:
            trace["selection_sources"].append("llm_recommend_neutral")

    if importance_present and isinstance(importance_index, dict):
        if clamp01(pos_scores.get(name), default=0.0) > 0.0:
            trace["selection_sources"].append("importance_positive")
        if clamp01(bad_scores.get(name), default=0.0) > 0.0:
            trace["selection_sources"].append("importance_bad_penalty")

    return trace


def filter_space(
    space: List[Dict[str, Any]],
    *,
    require_explicit: bool,
    allow_unknown_explicit: bool,
    max_risk: str,
    skip_needs_search_confirmation: bool,
) -> List[Dict[str, Any]]:
    """Filter boot parameter space by risk and requirements."""
    risk_order = {"low": 0, "medium": 1, "high": 2}
    max_risk_v = risk_order.get(max_risk.lower(), 1)

    filtered: List[Dict[str, Any]] = []
    for item in space:
        item = apply_runtime_search_controls(item)
        name = item.get("name")
        if not is_valid_boot_name(name):
            continue

        risk = str(item.get("risk", "low")).lower()
        if risk_order.get(risk, 1) > max_risk_v:
            continue

        requires_explicit = item.get("requires_explicit_set")
        if require_explicit:
            if requires_explicit is False and not _search_space_has_non_default_choice(item):
                continue
            if requires_explicit is None and not allow_unknown_explicit:
                continue

        ss = item.get("search_space")
        if not isinstance(ss, dict) or not ss:
            continue

        if skip_needs_search_confirmation and bool(ss.get("needs_search_confirmation", False)):
            continue

        filtered.append(item)

    return filtered


def _sample_integer_from_range(search: Dict[str, Any], rng: random.Random) -> Optional[int]:
    """Sample integer value from range."""
    r = search.get("range") or {}
    low = r.get("min")
    high = r.get("max")
    step = r.get("step") or 1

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
        p2_vals = []
        v = 1
        while v < low_i:
            v <<= 1
        while v <= high_i:
            p2_vals.append(v)
            v <<= 1
        if p2_vals:
            val = rng.choice(p2_vals)
        else:
            val = low_i
    else:
        count = ((high_i - low_i) // step_i) + 1
        idx = rng.randint(0, max(0, count - 1))
        val = low_i + idx * step_i

    if step_i > 1:
        val = low_i + ((val - low_i) // step_i) * step_i
    return max(low_i, min(high_i, val))


def sample_one_value(item: Dict[str, Any], rng: random.Random) -> Optional[Any]:
    """Sample a single value from item's search space."""
    search = item.get("search_space") or {}
    vtype = str(search.get("variable_type", "")).lower()

    if vtype in {"boolean", "bool"}:
        opts = search.get("options")
        if isinstance(opts, list) and opts:
            return rng.choice(opts)
        return rng.choice([0, 1])

    if vtype == "enum":
        opts = search.get("options")
        if isinstance(opts, list) and opts:
            return rng.choice(opts)
        return item.get("recommended_value")

    if vtype == "integer":
        val = _sample_integer_from_range(search, rng)
        if val is not None:
            return val
        return item.get("recommended_value")

    if vtype == "string":
        opts = search.get("options")
        if isinstance(opts, list) and opts:
            return rng.choice(opts)
        return search.get("default", item.get("recommended_value"))

    return item.get("recommended_value")


def _resolve_flag_token(item: Dict[str, Any], enabled: bool) -> Optional[str]:
    """Resolve kernel command line token for flag parameter."""
    name = normalize_boot_name(item.get("name", ""))
    examples = ((item.get("cmdline_syntax") or {}).get("examples") or [])
    neg_example = None
    if isinstance(examples, list):
        for ex in examples:
            exs = str(ex).strip()
            if exs.startswith("no") and exs != name:
                neg_example = exs
                break

    if enabled:
        return name
    return neg_example


def _token_for_param(name: str, value: Any) -> str:
    """Generate kernel command line token for parameter."""
    name = normalize_boot_name(name)
    if value is None:
        return name
    return f"{name}={value}"


def _is_same_as_default(item: Dict[str, Any], sampled_value: Any) -> bool:
    """Check if sampled value equals default."""
    default_value = item.get("default_value")
    ptype = str(item.get("type", "")).lower()

    if ptype == "flag":
        # flag default unknown -> cannot assert equal
        if default_value is None:
            return False
        return normalize_scalar(default_value) == bool(sampled_value)

    return normalize_scalar(default_value) == normalize_scalar(sampled_value)


def _pack_tokens_to_budget(candidates: List[Tuple[str, Any]], cmdline_budget: int) -> Dict[str, Any]:
    """Pack parameter tokens into command line budget using best-fit greedy."""
    if cmdline_budget <= 0:
        return {}

    remaining = list(candidates)
    selected: Dict[str, Any] = {}
    used = 0

    while remaining:
        remain_budget = cmdline_budget - used
        fit_idx = -1
        fit_len = -1
        for i, (name, value) in enumerate(remaining):
            token = _token_for_param(name, value)
            token_len = len(token) + (1 if used > 0 else 0)
            if token_len <= remain_budget and token_len > fit_len:
                fit_idx = i
                fit_len = token_len

        if fit_idx < 0:
            break

        name, value = remaining.pop(fit_idx)
        selected[name] = value
        used += fit_len

    return selected


def _weighted_sample_without_replacement(
    items: List[Dict[str, Any]],
    k: int,
    usage_counts: Dict[str, int],
    alpha: float,
    strategy: str,
    recommendation_index: Optional[Dict[str, Dict[str, Any]]],
    recommend_avoid_penalty: float,
    importance_index: Optional[Dict[str, Any]],
    importance_bad_penalty: float,
    rng: random.Random,
) -> List[Dict[str, Any]]:
    """Sample k items without replacement using weighted random sampling."""
    if not items or k <= 0:
        return []

    alpha = max(0.0, float(alpha))
    pool = list(items)
    selected: List[Dict[str, Any]] = []

    while pool and len(selected) < k:
        weights: List[float] = []
        for item in pool:
            name = normalize_boot_name(item.get("name", ""))
            count = usage_counts.get(name, 0)
            # lower count => higher weight
            weight = 1.0 / ((count + 1.0) ** alpha)
            recommendation = (recommendation_index or {}).get(name)
            weight = _apply_strategy_param_weight(
                weight,
                strategy,
                recommendation,
                recommend_avoid_penalty=recommend_avoid_penalty,
                importance_index=importance_index,
                param_name=name,
                importance_bad_penalty=importance_bad_penalty,
            )
            weights.append(max(1e-12, weight))

        total = sum(weights)
        if total <= 0:
            idx = rng.randrange(len(pool))
        else:
            r = rng.uniform(0.0, total)
            idx = 0
            acc = 0.0
            for i, w in enumerate(weights):
                acc += w
                if acc >= r:
                    idx = i
                    break

        selected.append(pool.pop(idx))

    return selected


def sparse_sample_candidate(
    space: List[Dict[str, Any]],
    rng: random.Random,
    *,
    strategy: str,
    active_ratio: float,
    min_params: int,
    max_params: int,
    cmdline_budget: int,
    usage_counts: Optional[Dict[str, int]] = None,
    balance_alpha: float = 1.0,
    over_sample_factor: float = 3.0,
    recommendation_index: Optional[Dict[str, Dict[str, Any]]] = None,
    recommend_avoid_penalty: float = 1.0,
    importance_index: Optional[Dict[str, Any]] = None,
    importance_bad_penalty: float = 1.0,
) -> Dict[str, Any]:
    """Sample sparse parameter candidate without trace."""
    params, _ = sparse_sample_candidate_with_trace(
        space,
        rng,
        strategy=strategy,
        active_ratio=active_ratio,
        min_params=min_params,
        max_params=max_params,
        cmdline_budget=cmdline_budget,
        usage_counts=usage_counts,
        balance_alpha=balance_alpha,
        over_sample_factor=over_sample_factor,
        recommendation_index=recommendation_index,
        recommend_avoid_penalty=recommend_avoid_penalty,
        importance_index=importance_index,
        importance_bad_penalty=importance_bad_penalty,
    )
    return params


def sparse_sample_candidate_with_trace(
    space: List[Dict[str, Any]],
    rng: random.Random,
    *,
    strategy: str,
    active_ratio: float,
    min_params: int,
    max_params: int,
    cmdline_budget: int,
    usage_counts: Optional[Dict[str, int]] = None,
    balance_alpha: float = 1.0,
    over_sample_factor: float = 3.0,
    recommendation_index: Optional[Dict[str, Dict[str, Any]]] = None,
    recommend_avoid_penalty: float = 1.0,
    importance_index: Optional[Dict[str, Any]] = None,
    importance_bad_penalty: float = 1.0,
) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """Sample sparse parameter candidate with trace metadata."""
    if not space:
        return {}, {}

    n = len(space)
    k_target = max(min_params, int(round(n * active_ratio)))
    k = max(1, min(max_params, min(k_target, n)))

    pool_size = min(n, max(k, int(round(k * max(1.0, over_sample_factor)))))
    sampled_items = _weighted_sample_without_replacement(
        space,
        pool_size,
        usage_counts=usage_counts or {},
        alpha=balance_alpha,
        strategy=strategy,
        recommendation_index=recommendation_index,
        recommend_avoid_penalty=recommend_avoid_penalty,
        importance_index=importance_index,
        importance_bad_penalty=importance_bad_penalty,
        rng=rng,
    )

    candidates: List[Tuple[str, Any]] = []
    trace_candidates: Dict[str, Dict[str, Any]] = {}
    for item in sampled_items:
        item = apply_runtime_search_controls(item)
        name = normalize_boot_name(item.get("name", ""))
        if not is_valid_boot_name(name):
            continue

        recommendation = (recommendation_index or {}).get(name)
        sampled_value, value_source = _sample_value_for_strategy(
            item,
            rng,
            strategy,
            recommendation,
            importance_index=importance_index,
        )
        if sampled_value is None and str(item.get("type", "")).lower() != "flag":
            continue

        if is_blacklisted_sampled_value(name, sampled_value):
            continue

        if _is_same_as_default(item, sampled_value):
            continue

        ptype = str(item.get("type", "")).lower()
        trace = _build_param_trace(
            strategy,
            item,
            recommendation,
            importance_index,
            sampled_value,
            value_source,
        )
        if ptype == "flag":
            token = _resolve_flag_token(item, bool(sampled_value))
            if token:
                candidates.append((token, None))
                trace_candidates[token] = trace
            continue

        candidates.append((name, sampled_value))
        trace_candidates[name] = trace

    # keep sparse upper bound and then pack by budget
    if len(candidates) > max_params:
        candidates = rng.sample(candidates, max_params)

    params = _pack_tokens_to_budget(candidates, cmdline_budget=cmdline_budget)
    trace = {
        key: trace_candidates.get(key, {"name": normalize_boot_name(key), "sampled_value": value, "selection_sources": ["history_balance"], "value_source": "search_space_random"})
        for key, value in params.items()
    }
    return params, trace
