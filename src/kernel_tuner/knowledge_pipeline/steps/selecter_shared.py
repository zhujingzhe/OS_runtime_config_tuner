import json
from typing import Any, Dict, List, Optional


DEFAULT_OS_CAPABILITIES_TARGETS = {
    "metrics": [
        {"name": "syscall_ops_sec", "direction": "higher_is_better", "domain": "syscall/context_switch"},
        {"name": "ctx_switch_ops_sec", "direction": "higher_is_better", "domain": "syscall/context_switch"},
        {"name": "page_fault_ops_sec", "direction": "higher_is_better", "domain": "memory_fault_mmap"},
        {"name": "mmap_ops_sec", "direction": "higher_is_better", "domain": "memory_fault_mmap"},
        {"name": "sched_contention_sec", "direction": "lower_is_better", "domain": "scheduler_lock_contention"},
        {"name": "tcp_loopback_p99_usec", "direction": "lower_is_better", "domain": "tcp_loopback_latency"},
        {"name": "vfs_shm_p99_ns", "direction": "lower_is_better", "domain": "vfs_shm_latency"},
    ],
    "domain_hints": {
        "syscall/context_switch": ["sched", "rcu", "nohz", "timer", "irq", "preempt", "cgroup", "psi", "isolation"],
        "memory_fault_mmap": ["vm", "mm", "page", "huge", "numa", "slab", "slub"],
        "scheduler_lock_contention": ["sched", "cgroup", "psi", "rcu"],
        "tcp_loopback_latency": ["net", "tcp", "congestion", "qdisc", "fq", "rmem", "wmem"],
        "vfs_shm_latency": ["fs", "vfs", "dentry", "inode", "dirty", "writeback", "shmem"],
    },
}


BOOT_SEARCH_SPACE_HARD_CONTROLS = {
    "hugepages": {
        "max": 4096,
        "reason": "control patch: clamp hugepages upper bound to avoid dangerous oversized reservations",
    }
}


def lower_set(values: Any) -> set:
    if not values:
        return set()
    if isinstance(values, list):
        return {str(v).strip().lower() for v in values if str(v).strip()}
    return {str(values).strip().lower()} if str(values).strip() else set()


def contains_any(haystack: str, needles: List[str]) -> bool:
    h = (haystack or "").lower()
    return any(n.lower() in h for n in needles)


def summarize_tags(items: List[Dict[str, Any]], max_tags: int = 120) -> Dict[str, Any]:
    tag_counter: Dict[str, int] = {}
    with_tags = 0
    for item in items:
        tags = lower_set(item.get("tags")) | lower_set(item.get("generated_tags"))
        if tags:
            with_tags += 1
        for t in tags:
            tag_counter[t] = tag_counter.get(t, 0) + 1

    top_tags = sorted(tag_counter.items(), key=lambda x: x[1], reverse=True)[:max_tags]
    return {
        "total_items": len(items),
        "items_with_any_tag": with_tags,
        "unique_tag_count": len(tag_counter),
        "top_tags": top_tags,
    }


def tag_summary_to_text(summary: Dict[str, Any]) -> str:
    if not summary:
        return "{}"
    return json.dumps(summary, ensure_ascii=False, indent=2)


def machine_profile_to_text(profile: Optional[Dict[str, Any]]) -> str:
    if not profile:
        return "{}"

    compact = {
        "source": profile.get("source"),
        "host": profile.get("host"),
        "kernel": profile.get("kernel", {}),
        "arch": profile.get("arch", {}),
        "cpu": {
            "vendor": profile.get("cpu", {}).get("vendor"),
            "model_name": profile.get("cpu", {}).get("model_name"),
            "logical_cpus": profile.get("cpu", {}).get("logical_cpus"),
            "is_intel": profile.get("cpu", {}).get("is_intel"),
            "is_amd": profile.get("cpu", {}).get("is_amd"),
        },
        "topology": profile.get("topology", {}),
        "sysfs_features": profile.get("sysfs_features", {}),
    }
    return json.dumps(compact, ensure_ascii=False, indent=2)
