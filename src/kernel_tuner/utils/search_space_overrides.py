from __future__ import annotations

import json
from copy import deepcopy
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, Optional


DEFAULT_BOOT_OVERRIDE_RELATIVE_PATH = Path("data/inventory/boot_search_space_overrides.json")


def project_root() -> Path:
    return Path(__file__).resolve().parents[3]


def default_boot_override_path() -> Path:
    return project_root() / DEFAULT_BOOT_OVERRIDE_RELATIVE_PATH


def normalize_boot_param_name(name: Any) -> str:
    text = str(name or "").strip()
    if text.endswith("="):
        text = text[:-1]
    return text


@lru_cache(maxsize=8)
def load_boot_search_overrides(path_str: Optional[str] = None) -> Dict[str, Dict[str, Any]]:
    path = Path(path_str) if path_str else default_boot_override_path()
    if not path.exists() or path.stat().st_size == 0:
        return {}
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except Exception:
        return {}
    if not isinstance(data, dict):
        return {}

    normalized: Dict[str, Dict[str, Any]] = {}
    for key, value in data.items():
        if not isinstance(value, dict):
            continue
        nk = normalize_boot_param_name(key)
        if nk:
            normalized[nk] = value
    return normalized


def _append_note(existing: Any, extra: str) -> str:
    base = str(existing or "").strip()
    extra = str(extra or "").strip()
    if not extra:
        return base
    if not base:
        return extra
    if extra in base:
        return base
    return f"{base} | {extra}"


def apply_boot_search_override(item: Dict[str, Any], overrides: Optional[Dict[str, Dict[str, Any]]] = None) -> Dict[str, Any]:
    normalized_name = normalize_boot_param_name(item.get("name") or item.get("path") or "")
    if not normalized_name:
        return item

    active_overrides = overrides if overrides is not None else load_boot_search_overrides()
    override = active_overrides.get(normalized_name)
    if not override:
        return item

    cloned = deepcopy(item)
    cloned["name"] = cloned.get("name", normalized_name)

    if "safe_range" in override:
        cloned["safe_range"] = override["safe_range"]
    if "risk" in override:
        cloned["risk"] = override["risk"]
    if "recommended_value" in override:
        cloned["recommended_value"] = override["recommended_value"]
    if "requires_explicit_set" in override:
        cloned["requires_explicit_set"] = override["requires_explicit_set"]

    ss = dict(cloned.get("search_space") or {})
    if "variable_type" in override:
        ss["variable_type"] = override["variable_type"]
    if "options" in override:
        ss["options"] = override["options"]
    if "distribution" in override:
        ss["distribution"] = override["distribution"]
    if "default" in override:
        ss["default"] = override["default"]
    if "options_exhaustive" in override:
        ss["options_exhaustive"] = override["options_exhaustive"]
    if "needs_search_confirmation" in override:
        ss["needs_search_confirmation"] = override["needs_search_confirmation"]
    if "search_confirmation_reason" in override:
        ss["search_confirmation_reason"] = override["search_confirmation_reason"]

    value_range = dict(ss.get("range") or {})
    range_override = override.get("range")
    if isinstance(range_override, dict):
        for key in ["min", "max", "step"]:
            if key in range_override:
                value_range[key] = range_override[key]
    if value_range:
        if isinstance(value_range.get("min"), (int, float)) and isinstance(value_range.get("max"), (int, float)):
            if int(value_range["min"]) > int(value_range["max"]):
                value_range["min"] = int(value_range["max"])
        ss["range"] = value_range

    note_parts = []
    if override.get("reason"):
        note_parts.append(str(override["reason"]))
    if override.get("source"):
        note_parts.append(f"source={override['source']}")
    notes_append = " ; ".join(note_parts)
    if notes_append:
        ss["notes"] = _append_note(ss.get("notes"), notes_append)

    cloned["search_space"] = ss
    return cloned
