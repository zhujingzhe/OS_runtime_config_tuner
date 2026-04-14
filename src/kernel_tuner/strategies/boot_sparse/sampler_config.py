"""Configuration constants and evaluator builders for boot sparse sampling."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict

from ...core.evaluation.os_capabilities import OSSystemCapabilities
from ...core.evaluation.micro_capabilities import MicroSystemCapabilities, MICRO_METRIC_DIRECTIONS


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
    """Resolve metric optimization directions based on evaluator type."""
    name = str(evaluator or "legacy").strip().lower()
    if name == "micro":
        return dict(MICRO_METRIC_DIRECTIONS)
    return dict(LEGACY_METRIC_DIRECTIONS)


def build_evaluator(evaluator: str, duration: int):
    """Build system capability evaluator instance."""
    name = str(evaluator or "legacy").strip().lower()
    if name == "micro":
        return MicroSystemCapabilities(duration_per_test=max(1, int(duration)))
    return OSSystemCapabilities(duration_per_test=max(1, int(duration)))


BOOT_RUNTIME_SEARCH_CONTROLS = {
    "hugepages": {
        "max": 4096,
    }
}

# Default blocked sampled values that are known to be dangerous on target hosts.
DEFAULT_BOOT_SAMPLING_VALUE_BLACKLIST: Dict[str, set] = {
    "mem=nn[KMG]@ss[KMG]": {"mem=4096M@0M"},
}

# Runtime blacklist used by sampler; can be overridden from JSON file.
BOOT_SAMPLING_VALUE_BLACKLIST: Dict[str, set] = {
    name: set(values) for name, values in DEFAULT_BOOT_SAMPLING_VALUE_BLACKLIST.items()
}


def normalize_boot_name(name: Any) -> str:
    """Normalize boot parameter name by removing trailing '='."""
    text = str(name or "").strip()
    if text.endswith("="):
        return text[:-1]
    return text


def is_blacklisted_sampled_value(name: str, value: Any) -> bool:
    """Check if a sampled value is blacklisted."""
    blocked_values = BOOT_SAMPLING_VALUE_BLACKLIST.get(normalize_boot_name(name))
    if not blocked_values:
        return False

    if isinstance(value, str):
        return value.strip() in blocked_values

    return value in blocked_values


def load_sampling_value_blacklist(path: Path) -> Dict[str, set]:
    """Load sampling value blacklist from JSON file, merging with defaults."""
    out: Dict[str, set] = {
        name: set(values) for name, values in DEFAULT_BOOT_SAMPLING_VALUE_BLACKLIST.items()
    }

    if not path.exists() or path.stat().st_size == 0:
        return out

    with open(path, "r", encoding="utf-8") as f:
        raw = json.load(f)

    if not isinstance(raw, dict):
        return out

    for raw_name, raw_values in raw.items():
        name = normalize_boot_name(raw_name)
        if not name:
            continue

        values: set = set()
        if isinstance(raw_values, list):
            for entry in raw_values:
                if entry is None:
                    continue
                values.add(str(entry).strip() if isinstance(entry, str) else entry)
        elif raw_values is not None:
            values.add(str(raw_values).strip() if isinstance(raw_values, str) else raw_values)

        if values:
            out[name] = values

    return out
