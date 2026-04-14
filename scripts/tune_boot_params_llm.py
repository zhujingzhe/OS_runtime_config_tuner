#!/usr/bin/env python3
import argparse
import json
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

current_dir = Path(__file__).resolve().parent
project_root = current_dir.parent
src_path = project_root / "src"
sys.path.append(str(src_path))

from kernel_tuner.remote.loadconfig import load_remote_config, resolve_remote_settings
from kernel_tuner.remote.ssh_manager import SSHManager
from kernel_tuner.actuators.grub_controller import GrubController
from kernel_tuner.core.evaluation.os_capabilities import OSSystemCapabilities
from kernel_tuner.knowledge_pipeline.core.llm_client import LLMClient


DANGEROUS_KEYS = {
    "console",
    "earlycon",
    "lockdown",
    "cgroup_no_v1",
    "mem",
}


def load_boot_space(path: Path) -> List[Dict[str, Any]]:
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
    if not isinstance(data, list):
        raise ValueError(f"boot optimization space must be list, got {type(data)}")
    return data


def append_jsonl(path: Path, row: Dict[str, Any]):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")


def save_json(path: Path, data: Any):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=4, ensure_ascii=False)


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


def is_valid_boot_name(name: str) -> bool:
    if not name or not isinstance(name, str):
        return False
    if name.endswith("="):
        return False
    if any(ch in name for ch in ["<", ">", " ", "\t", "\n"]):
        return False
    return True


def normalize_bool(v: Any) -> Optional[bool]:
    if isinstance(v, bool):
        return v
    if isinstance(v, (int, float)):
        return bool(v)
    if isinstance(v, str):
        s = v.strip().lower()
        if s in {"1", "true", "yes", "on", "enable", "enabled"}:
            return True
        if s in {"0", "false", "no", "off", "disable", "disabled"}:
            return False
    return None


def build_space_index(space: List[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    index = {}
    for item in space:
        name = item.get("name")
        if not is_valid_boot_name(name):
            continue
        if name in DANGEROUS_KEYS:
            continue
        risk = str(item.get("risk", "")).lower()
        if risk in {"high", "critical"}:
            continue
        index[name] = item
    return index


def compact_candidates_for_prompt(index: Dict[str, Dict[str, Any]], max_candidates: int = 80) -> List[Dict[str, Any]]:
    items = list(index.values())

    def score(x: Dict[str, Any]) -> Tuple[float, float]:
        conf = x.get("confidence")
        try:
            conf_v = float(conf) if conf is not None else 0.0
        except Exception:
            conf_v = 0.0
        risk = str(x.get("risk", "")).lower()
        risk_pen = 0.0 if risk in {"low", ""} else (0.1 if risk == "medium" else 0.5)
        return (conf_v - risk_pen, conf_v)

    items.sort(key=score, reverse=True)
    keep = items[:max_candidates]

    compact = []
    for it in keep:
        ss = it.get("search_space") or {}
        ss_compact = {
            "variable_type": ss.get("variable_type"),
            "options": (ss.get("options")[:6] if isinstance(ss.get("options"), list) else ss.get("options")),
            "range": ss.get("range"),
            "distribution": ss.get("distribution"),
            "default": ss.get("default"),
        }
        compact.append(
            {
                "name": it.get("name"),
                "type": it.get("type"),
                "risk": it.get("risk"),
                "category": it.get("category"),
                "safe_range": it.get("safe_range"),
                "recommended_value": it.get("recommended_value"),
                "cmdline_examples": ((it.get("cmdline_syntax") or {}).get("examples") or [])[:2],
                "enum_values": ((it.get("value_semantics") or {}).get("enum_values") or [])[:10],
                "search_space": ss_compact,
                "tags": (it.get("tags") or [])[:4],
                "generated_tags": (it.get("generated_tags") or [])[:4],
            }
        )
    return compact


def trim_candidates_for_context(candidates: List[Dict[str, Any]], max_chars: int = 12000) -> List[Dict[str, Any]]:
    trimmed = list(candidates)
    while trimmed:
        s = json.dumps(trimmed, ensure_ascii=False, separators=(",", ":"))
        if len(s) <= max_chars:
            return trimmed
        trimmed.pop()
    return []


def parse_json_loose(text: str) -> Optional[Dict[str, Any]]:
    if not text:
        return None
    m = re.search(r"```(?:json)?\s*(.*?)\s*```", text, re.DOTALL)
    if m:
        text = m.group(1)
    text = re.sub(r",\s*([\]}])", r"\1", text)
    try:
        obj = json.loads(text)
        return obj if isinstance(obj, dict) else None
    except Exception:
        pass
    try:
        s = text.find("{")
        e = text.rfind("}") + 1
        if s != -1 and e > s:
            obj = json.loads(text[s:e])
            return obj if isinstance(obj, dict) else None
    except Exception:
        pass
    return None


def build_llm_prompt(
    tuning_goal: str,
    baseline: Dict[str, Any],
    top_history: List[Dict[str, Any]],
    candidates: List[Dict[str, Any]],
    max_params: int,
    max_cmdline_bytes: int,
) -> str:
    return (
        "你是一位 Linux 内核 Boot 参数调优专家。\n"
        "任务：给出本轮‘实验候选配置’，用于一次性 boot 测试。\n"
        "你必须严格从候选参数集合中选，不得发明新参数名。\n\n"
        f"调优目标: {tuning_goal}\n\n"
        "本轮实验的硬目标（必须围绕这些指标优化）：\n"
        "- syscall_ops_sec: 越高越好\n"
        "- ctx_switch_ops_sec: 越高越好\n"
        "- page_fault_ops_sec: 越高越好\n"
        "- mmap_ops_sec: 越高越好\n"
        "- sched_contention_sec: 越低越好\n"
        "- tcp_loopback_p99_usec: 越低越好\n"
        "- vfs_shm_p99_ns: 越低越好\n\n"
        "当前 baseline 指标（final_mean_vector）:\n"
        f"{json.dumps(baseline, ensure_ascii=False)}\n\n"
        "历史最好结果（参考）:\n"
        f"{json.dumps(top_history, ensure_ascii=False)}\n\n"
        f"硬约束:\n- 最多推荐 {max_params} 个参数\n- 推荐结果用于 cmdline，必须考虑总长度限制，建议优先短 token\n"
        f"- 本地会做二次裁剪，目标上限 {max_cmdline_bytes} bytes\n"
        "- 避免高风险/可能失联参数\n\n"
        "候选参数集合（精简）:\n"
        f"{json.dumps(candidates, ensure_ascii=False, separators=(',', ':'))}\n\n"
        "输出要求：只返回 JSON object，不能有 markdown。格式:\n"
        "{\n"
        "  \"suggestions\": [\n"
        "    {\"name\": \"param\", \"value\": true_or_false_or_number_or_string_or_null, \"priority\": 0.0_to_1.0, \"reason\": \"short\"}\n"
        "  ]\n"
        "}\n"
        "说明:\n"
        "- 对 flag 参数：value 可用 true/false，true=启用该 flag，false=倾向禁用（若有 noxxx 会由本地映射）\n"
        "- priority 越高越重要，本地会按 priority 和 token 长度做预算装箱\n"
    )


def request_llm_suggestions(
    llm: LLMClient,
    prompt: str,
    max_attempts: int = 8,
) -> List[Dict[str, Any]]:
    attempt = 0
    last_resp = None
    while attempt < max_attempts:
        attempt += 1
        msgs = [{"role": "user", "content": prompt}]
        if attempt > 1:
            fix = "你上次输出无法解析为 JSON。请只输出合法 JSON object，包含 suggestions 数组。"
            if last_resp:
                fix += f"\n上次原文:\n<<<RAW_START>>>\n{last_resp}\n<<<RAW_END>>>"
            msgs.append({"role": "user", "content": fix})
        resp = llm.chat(msgs, temperature=0.0, max_tokens=2048, force_json=True)
        if not resp:
            time.sleep(1)
            continue
        last_resp = resp
        obj = parse_json_loose(resp)
        if not obj:
            time.sleep(1)
            continue
        arr = obj.get("suggestions", [])
        if isinstance(arr, list):
            out = []
            for x in arr:
                if isinstance(x, dict):
                    out.append(x)
            return out
    return []


def shard_candidates(candidates: List[Dict[str, Any]], shard_count: int) -> List[List[Dict[str, Any]]]:
    if shard_count <= 1 or len(candidates) <= 1:
        return [candidates]
    shard_count = max(1, min(shard_count, len(candidates)))
    shards = [[] for _ in range(shard_count)]
    for i, item in enumerate(candidates):
        shards[i % shard_count].append(item)
    return [s for s in shards if s]


def merge_suggestions(suggestion_groups: List[List[Dict[str, Any]]]) -> List[Dict[str, Any]]:
    best_by_name: Dict[str, Dict[str, Any]] = {}
    for group in suggestion_groups:
        for s in group:
            if not isinstance(s, dict):
                continue
            name = str(s.get("name", "")).strip()
            if not name:
                continue
            pri = s.get("priority", 0.5)
            try:
                pri_f = float(pri)
            except Exception:
                pri_f = 0.5
            old = best_by_name.get(name)
            if old is None:
                best_by_name[name] = s
                continue
            try:
                old_pri = float(old.get("priority", 0.5))
            except Exception:
                old_pri = 0.5
            if pri_f > old_pri:
                best_by_name[name] = s
    return list(best_by_name.values())


def resolve_flag_token(item: Dict[str, Any], enabled: bool) -> Optional[Tuple[str, Any]]:
    name = item.get("name")
    if not name:
        return None
    if enabled:
        return (name, None)

    examples = ((item.get("cmdline_syntax") or {}).get("examples") or [])
    for ex in examples:
        exs = str(ex).strip()
        if exs.startswith("no") and exs != name:
            return (exs, None)
    return None


def token_len(k: str, v: Any) -> int:
    return len(k) if (v is None or v == "") else len(f"{k}={v}")


def fit_cmdline_budget(
    suggestions: List[Dict[str, Any]],
    index: Dict[str, Dict[str, Any]],
    max_bytes: int,
    max_params: int,
) -> Tuple[Dict[str, Any], List[Dict[str, Any]]]:
    scored: List[Tuple[float, str, Any, str]] = []

    for s in suggestions:
        name = str(s.get("name", "")).strip()
        if name not in index:
            continue
        item = index[name]
        value = s.get("value")

        ptype = str(item.get("type", "")).lower()
        key = None
        val = None

        if ptype == "flag":
            b = normalize_bool(value)
            if b is None:
                b = True
            resolved = resolve_flag_token(item, enabled=b)
            if not resolved:
                continue
            key, val = resolved
        else:
            key = name
            if value is None:
                rv = item.get("recommended_value")
                if rv is None:
                    continue
                value = rv
            val = value

        pri = s.get("priority", 0.5)
        try:
            pri_f = float(pri)
        except Exception:
            pri_f = 0.5
        pri_f = max(0.0, min(1.0, pri_f))

        length = token_len(key, val)
        # 高优先级且短 token 更容易入选
        utility = pri_f / max(length, 1)
        scored.append((utility, key, val, str(s.get("reason", ""))))

    scored.sort(key=lambda x: x[0], reverse=True)

    params: Dict[str, Any] = {}
    packed: List[Dict[str, Any]] = []
    used = 0

    for _, k, v, reason in scored:
        if len(params) >= max_params:
            break
        tlen = token_len(k, v)
        add = tlen if used == 0 else (tlen + 1)
        if used + add > max_bytes:
            continue

        if k in params:
            continue

        # Avoid both foo and nofoo together.
        if k.startswith("no") and k[2:] in params:
            continue
        if ("no" + k) in params:
            continue

        params[k] = v
        used += add
        packed.append({"token": k if v is None else f"{k}={v}", "bytes": tlen, "reason": reason})

    return params, packed


def score_vs_baseline(metrics: Dict[str, float], baseline: Dict[str, float]) -> float:
    eps = 1e-9

    def up(k: str) -> float:
        m, b = metrics.get(k), baseline.get(k)
        if m is None or b is None:
            return 1.0
        return float(m) / max(float(b), eps)

    def down(k: str) -> float:
        m, b = metrics.get(k), baseline.get(k)
        if m is None or b is None:
            return 1.0
        return max(float(b), eps) / max(float(m), eps)

    vals = [
        up("syscall_ops_sec"),
        up("ctx_switch_ops_sec"),
        up("page_fault_ops_sec"),
        up("mmap_ops_sec"),
        down("sched_contention_sec"),
        down("tcp_loopback_p99_usec"),
        down("vfs_shm_p99_ns"),
    ]
    return sum(vals) / len(vals)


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


def top_history_rows(history_path: Path, k: int = 3) -> List[Dict[str, Any]]:
    if not history_path.exists():
        return []
    rows = []
    with open(history_path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                rows.append(json.loads(line))
            except Exception:
                continue
    ok = [x for x in rows if x.get("status") == "success"]
    ok.sort(key=lambda r: r.get("score", 0.0), reverse=True)
    return ok[:k]


def main():
    parser = argparse.ArgumentParser(description="Pure LLM boot tuning loop")
    parser.add_argument("--model", default="llama-3.3-70b")
    parser.add_argument(
        "--space",
        default="data/LLM_process_paramter/llama-3.3-70b/select/boot_optimization_space.json",
    )
    parser.add_argument("--trials", type=int, default=8)
    parser.add_argument("--max-candidates", type=int, default=80)
    parser.add_argument("--max-params", type=int, default=14)
    parser.add_argument("--max-cmdline-bytes", type=int, default=850)
    parser.add_argument("--llm-concurrency", type=int, default=10, help="parallel LLM windows for candidate shards")
    parser.add_argument("--repeats", type=int, default=12)
    parser.add_argument("--duration", type=int, default=8)
    parser.add_argument("--interval", type=int, default=1)
    parser.add_argument(
        "--tuning-goal",
        default="提升 OSSystemCapabilities 指标综合得分（吞吐更高、延迟更低），并保持系统稳定。",
    )
    parser.add_argument("--setup", action="store_true")
    parser.add_argument("--proposal-only", action="store_true", help="only generate LLM suggestions and budget-fit params; no reboot/eval")
    parser.add_argument("--history", default="data/experiments/boot_tuning_llm_history.jsonl")
    parser.add_argument("--best-out", default="data/experiments/boot_tuning_llm_best.json")
    args = parser.parse_args()

    space_path = (project_root / args.space).resolve()
    history_path = (project_root / args.history).resolve()
    best_path = (project_root / args.best_out).resolve()

    space = load_boot_space(space_path)
    index = build_space_index(space)
    candidates = compact_candidates_for_prompt(index, max_candidates=args.max_candidates)
    candidates = trim_candidates_for_context(candidates, max_chars=12000)

    print(f"Loaded boot space: total={len(space)}, usable={len(index)}, prompt_candidates={len(candidates)}")

    if args.setup:
        ssh = create_ssh()
        try:
            GrubController(ssh).setup_one_shot_boot_env()
            print("[Setup] one-shot grub env prepared")
        finally:
            ssh.close()
        return

    print("[Baseline] collecting capability vector...")
    base_eval = OSSystemCapabilities(duration_per_test=args.duration)
    try:
        base_summary = base_eval.get_capability_vector_with_repeats(
            repeats=max(1, args.repeats),
            interval_sec=max(0, args.interval),
        )
    finally:
        base_eval.close()
    baseline = base_summary["final_mean_vector"]
    baseline_conf = extract_confidence(base_summary)

    llm = LLMClient(args.model)
    best = None
    best_score = float("-inf")

    for t in range(1, args.trials + 1):
        hist = top_history_rows(history_path, k=3)
        prompt = build_llm_prompt(
            tuning_goal=args.tuning_goal,
            baseline=baseline,
            top_history=hist,
            candidates=candidates,
            max_params=args.max_params,
            max_cmdline_bytes=args.max_cmdline_bytes,
        )

        # Parallel LLM windows: shard candidate pool and query concurrently.
        shard_count = max(1, min(args.llm_concurrency, 10))
        candidate_shards = shard_candidates(candidates, shard_count)
        suggestion_groups: List[List[Dict[str, Any]]] = []

        if len(candidate_shards) == 1:
            suggestions = request_llm_suggestions(llm, prompt)
            suggestion_groups.append(suggestions)
        else:
            with ThreadPoolExecutor(max_workers=len(candidate_shards)) as ex:
                futures = []
                for shard in candidate_shards:
                    shard_prompt = build_llm_prompt(
                        tuning_goal=args.tuning_goal,
                        baseline=baseline,
                        top_history=hist,
                        candidates=shard,
                        max_params=args.max_params,
                        max_cmdline_bytes=args.max_cmdline_bytes,
                    )
                    futures.append(
                        ex.submit(
                            request_llm_suggestions,
                            LLMClient(args.model),
                            shard_prompt,
                        )
                    )
                for fut in as_completed(futures):
                    try:
                        suggestion_groups.append(fut.result())
                    except Exception:
                        suggestion_groups.append([])

            suggestions = merge_suggestions(suggestion_groups)

        params, packed = fit_cmdline_budget(
            suggestions,
            index,
            max_bytes=max(64, args.max_cmdline_bytes),
            max_params=max(1, args.max_params),
        )

        start_ts = datetime.now().isoformat()
        status = "success"
        metrics = None
        metrics_confidence = None
        overall_confidence = 0.0
        score = 0.0
        err = None

        if not params:
            status = "failed"
            err = "LLM produced no valid params under budget"
            print(f"[Trial {t}] no valid params")
        elif args.proposal_only:
            status = "proposal_only"
            print(
                f"[Trial {t}] proposal-only: packed {len(params)} params, "
                f"bytes~{sum(x['bytes'] for x in packed)}, suggestions={len(suggestions)}"
            )
        else:
            try:
                print(f"[Trial {t}] apply {len(params)} params, packed_bytes~{sum(x['bytes'] for x in packed)}")
                ssh = create_ssh()
                try:
                    GrubController(ssh).apply_via_grub_reboot(params)
                finally:
                    ssh.close()

                ev = OSSystemCapabilities(duration_per_test=args.duration)
                try:
                    summary = ev.get_capability_vector_with_repeats(
                        repeats=max(1, args.repeats),
                        interval_sec=max(0, args.interval),
                    )
                    metrics = summary["final_mean_vector"]
                    conf_obj = extract_confidence(summary)
                    metrics_confidence = conf_obj["per_metric"]
                    overall_confidence = conf_obj["overall"]
                finally:
                    ev.close()

                score = score_vs_baseline(metrics, baseline)
                print(f"[Trial {t}] score={score:.6f}, confidence={overall_confidence:.4f}")
            except Exception as e:
                status = "failed"
                err = str(e)
                print(f"[Trial {t}] failed: {e}")

        row = {
            "timestamp": start_ts,
            "trial": t,
            "status": status,
            "score": score,
            "params": params,
            "packed": packed,
            "metrics": metrics,
            "metrics_confidence": metrics_confidence,
            "overall_confidence": overall_confidence,
            "baseline": baseline,
            "baseline_overall_confidence": baseline_conf["overall"],
            "baseline_metrics_confidence": baseline_conf["per_metric"],
            "llm_concurrency": min(max(1, args.llm_concurrency), 10),
            "suggestions_count": len(suggestions),
            "error": err,
        }
        append_jsonl(history_path, row)

        if status == "success" and score > best_score:
            best_score = score
            best = row
            save_json(best_path, best)
            print(f"[Trial {t}] new best={best_score:.6f}")

    if best:
        print("=== Best (LLM) ===")
        print(json.dumps(best, indent=2, ensure_ascii=False))
    else:
        print("No successful trials, check history.")


if __name__ == "__main__":
    main()
