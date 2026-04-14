import json
import re
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .selecter_shared import contains_any, lower_set


def _default_sysctl_low_roi_rules() -> Dict[str, Any]:
    return {
        "version": 1,
        "default_reason": "sysctl_low_roi_or_default_sufficient",
        "matchers": {
            "exact": [
                "fs.nr_open",
                "kernel.pid_max",
                "kernel.threads-max",
                "kernel.randomize_va_space",
                "kernel.kptr_restrict",
                "kernel.dmesg_restrict",
                "kernel.perf_event_paranoid",
                "kernel.yama.ptrace_scope",
                "fs.protected_fifos",
                "fs.protected_hardlinks",
                "fs.protected_regular",
                "fs.protected_symlinks",
                "fs.suid_dumpable",
            ],
            "prefix": [
                "fs.inotify.",
                "user.max_",
            ],
            "contains": [],
            "regex": [],
        },
        "reason_overrides": {
            "fs.nr_open": "sysctl_low_roi_or_default_sufficient",
        },
    }


@lru_cache(maxsize=1)
def _load_sysctl_low_roi_rules() -> Dict[str, Any]:
    path = Path(__file__).resolve().parent / "sysctl_low_roi_rules.json"
    defaults = _default_sysctl_low_roi_rules()

    if not path.exists():
        return defaults

    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict):
            return defaults

        matchers = data.get("matchers") if isinstance(data.get("matchers"), dict) else {}
        reason_overrides = data.get("reason_overrides") if isinstance(data.get("reason_overrides"), dict) else {}

        return {
            "version": data.get("version", defaults["version"]),
            "default_reason": str(data.get("default_reason") or defaults["default_reason"]),
            "matchers": {
                "exact": [str(x).strip().lower() for x in (matchers.get("exact") or []) if str(x).strip()],
                "prefix": [str(x).strip().lower() for x in (matchers.get("prefix") or []) if str(x).strip()],
                "contains": [str(x).strip().lower() for x in (matchers.get("contains") or []) if str(x).strip()],
                "regex": [str(x).strip() for x in (matchers.get("regex") or []) if str(x).strip()],
            },
            "reason_overrides": {
                str(k).strip().lower(): str(v).strip()
                for k, v in reason_overrides.items()
                if str(k).strip() and str(v).strip()
            },
        }
    except Exception as e:
        print(f"[Warn] Failed to load sysctl_low_roi_rules.json: {e}; fallback to defaults.")
        return defaults


def _match_sysctl_low_roi_reason(name: str) -> Optional[str]:
    lname = str(name or "").strip().lower()
    if not lname:
        return None

    rules = _load_sysctl_low_roi_rules()
    matchers = rules.get("matchers", {}) if isinstance(rules.get("matchers", {}), dict) else {}
    default_reason = str(rules.get("default_reason") or "sysctl_low_roi_or_default_sufficient")
    reason_overrides = rules.get("reason_overrides", {}) if isinstance(rules.get("reason_overrides", {}), dict) else {}

    exact = set(matchers.get("exact") or [])
    if lname in exact:
        return reason_overrides.get(lname, default_reason)

    for p in (matchers.get("prefix") or []):
        if p and lname.startswith(p):
            return reason_overrides.get(lname, default_reason)

    for s in (matchers.get("contains") or []):
        if s and s in lname:
            return reason_overrides.get(lname, default_reason)

    for pattern in (matchers.get("regex") or []):
        try:
            if re.search(pattern, lname):
                return reason_overrides.get(lname, default_reason)
        except re.error:
            continue

    return None


def coarse_filter_by_irrelevant_tags(items: List[Dict[str, Any]], param_type: str) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    kept: List[Dict[str, Any]] = []
    dropped: List[Dict[str, Any]] = []

    irrelevant_markers = {
        "blacklist_hit",
        "not_performance_related",
        "security_only",
        "deprecated_or_noop",
        "debug_or_trace_only",
    }

    for item in items:
        tags = lower_set(item.get("tags")) | lower_set(item.get("generated_tags"))

        if tags and any(t in irrelevant_markers for t in tags):
            dropped.append({"name": item.get("name"), "reason": "coarse_irrelevant_tags", "item": item})
            continue

        if tags and ("likely_irrelevant" in tags or "hardware_specific_unmatched" in tags):
            dropped.append({"name": item.get("name"), "reason": "coarse_suspect_irrelevant_tags", "item": item})
            continue

        kept.append(item)

    return kept, dropped


def coarse_filter_by_tags(
    items: List[Dict[str, Any]],
    allow_tags: List[str],
    allow_substrings: List[str],
    deny_tags: List[str],
) -> Tuple[List[Dict[str, Any]], Dict[str, str]]:
    kept: List[Dict[str, Any]] = []
    dropped: Dict[str, str] = {}

    allow_tags_set = {t.lower() for t in allow_tags}
    deny_tags_set = {t.lower() for t in deny_tags}

    for item in items:
        name = item.get("name") or item.get("path") or "<unknown>"
        tags = lower_set(item.get("tags")) | lower_set(item.get("generated_tags"))
        blob = f"{name} {item.get('description', '')} {item.get('notes', '')}"

        if "blacklist_hit" in tags or (tags & deny_tags_set):
            dropped[str(name)] = "粗筛：命中黑名单标签"
            continue

        hit = bool(tags & allow_tags_set) or contains_any(blob, allow_substrings)
        if not hit:
            dropped[str(name)] = "粗筛：标签/关键词与目标指标无明显关联"
            continue

        kept.append(item)

    return kept, dropped


def hard_filter_irrelevant_configs(items: List[Dict[str, Any]], param_type: str) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    kept: List[Dict[str, Any]] = []
    dropped: List[Dict[str, Any]] = []

    rules: List[Tuple[str, List[str]]] = [
        ("debug_or_trace_only", [
            "ftrace", "function_tracer", "trace", "tracing", "kprobes", "uprobes",
            "kgdb", "kdb", "lockdep", "debug", "sched_debug", "drm.debug", "dynamic_debug",
            "printk.time", "initcall_debug", "earlyprintk", "ignore_loglevel",
        ]),
        ("security_only", [
            "selinux", "apparmor", "ima", "evm", "integrity", "audit", "lsm", "lockdown",
            "mce=", "nomce", "spectre", "ibrs", "ibpb", "stibp", "mds", "tsx",
        ]),
        ("install_or_recovery_only", [
            "single", "rescue", "emergency", "rd.break", "rootflags", "rootfstype", "init=",
            "systemd.unit=", "rd.luks", "rd.lvm", "rd.md",
        ]),
        ("display_audio_peripheral", [
            "drm", "amdgpu", "radeon", "nouveau", "i915", "snd_", "alsa", "hda", "usbcore",
            "bluetooth", "btusb", "hid", "psmouse", "i8042", "vga", "fbcon",
        ]),
        ("container_or_orchestration_only", [
            "kube", "kubernetes", "container", "docker", "podman", "cri", "cgroup2",
        ]),
    ]

    for item in items:
        name = str(item.get("name", ""))
        desc = str(item.get("description", ""))
        text = (name + " " + desc).lower()

        if param_type == "sysctl":
            low_roi_reason = _match_sysctl_low_roi_reason(name)
            if low_roi_reason:
                dropped.append({
                    "name": item.get("name"),
                    "reason": low_roi_reason,
                    "item": item,
                })
                continue

        matched_reason = None
        for reason, needles in rules:
            if contains_any(text, needles):
                matched_reason = reason
                break

        if matched_reason:
            dropped.append({
                "name": item.get("name"),
                "reason": matched_reason,
                "item": item,
            })
        else:
            kept.append(item)

    return kept, dropped


def hard_filter_by_machine_profile(
    items: List[Dict[str, Any]],
    target_profile: Optional[Dict[str, Any]],
) -> Tuple[List[Dict[str, Any]], Dict[str, str]]:
    if not target_profile:
        return items, {}

    arch = str(target_profile.get("arch", {}).get("machine", "")).lower()
    is_x86 = arch in {"x86_64", "amd64"}
    is_arm64 = arch in {"aarch64", "arm64"}

    cpu_info = target_profile.get("cpu", {}) if isinstance(target_profile.get("cpu", {}), dict) else {}
    is_intel = bool(cpu_info.get("is_intel"))
    is_amd = bool(cpu_info.get("is_amd"))

    topo = target_profile.get("topology", {}) if isinstance(target_profile.get("topology", {}), dict) else {}
    has_numa = bool(topo.get("has_numa"))
    smt_control_available = bool(topo.get("smt_control_available"))

    sysfs_features = (
        target_profile.get("sysfs_features", {})
        if isinstance(target_profile.get("sysfs_features", {}), dict)
        else {}
    )

    kept: List[Dict[str, Any]] = []
    dropped: Dict[str, str] = {}

    for item in items:
        name = str(item.get("name") or item.get("path") or "<unknown>")
        blob = (
            f"{name} "
            f"{item.get('description', '')} "
            f"{item.get('notes', '')} "
            f"{' '.join(item.get('tags', []) if isinstance(item.get('tags', []), list) else [])} "
            f"{' '.join(item.get('generated_tags', []) if isinstance(item.get('generated_tags', []), list) else [])}"
        ).lower()

        if is_x86 and any(tok in blob for tok in ["arm64", "aarch64", "armv8", "armv9", "arm."]):
            dropped[name] = "机器硬过滤：目标机为 x86_64，参数含 ARM 架构语义"
            continue
        if is_arm64 and any(tok in blob for tok in ["x86_64", "x86.", "intel_pstate", "kvm_intel", "intel_iommu", "amd_iommu"]):
            dropped[name] = "机器硬过滤：目标机为 arm64，参数含 x86 专属语义"
            continue

        if is_intel and any(tok in blob for tok in ["amd_pstate", "amd_iommu", "kvm_amd"]):
            dropped[name] = "机器硬过滤：Intel 机器，参数为 AMD 专属"
            continue
        if is_amd and any(tok in blob for tok in ["intel_pstate", "intel_iommu", "kvm_intel"]):
            dropped[name] = "机器硬过滤：AMD 机器，参数为 Intel 专属"
            continue

        if (not has_numa) and any(tok in blob for tok in ["numa_balancing", "zone_reclaim_mode", "/sys/devices/system/node/"]):
            dropped[name] = "机器硬过滤：目标机无 NUMA 拓扑"
            continue
        if (not smt_control_available) and any(tok in blob for tok in ["/smt/", "smt.", "smt_"]):
            dropped[name] = "机器硬过滤：目标机不支持 SMT 控制接口"
            continue

        if (not bool(sysfs_features.get("intel_pstate", False))) and "intel_pstate" in blob:
            dropped[name] = "机器硬过滤：目标机缺少 /sys/.../intel_pstate"
            continue
        if (not bool(sysfs_features.get("amd_pstate", False))) and "amd_pstate" in blob:
            dropped[name] = "机器硬过滤：目标机缺少 /sys/.../amd_pstate"
            continue

        kept.append(item)

    return kept, dropped
