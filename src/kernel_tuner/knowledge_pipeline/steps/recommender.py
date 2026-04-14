from __future__ import annotations

import importlib.util
import json
import re
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from ..core.llm_client import LLMClient
from .selecter import DEFAULT_OS_CAPABILITIES_TARGETS
from .target_machine_profile import TargetMachineProfileCollector


VALID_ACTIONS = {"prefer", "neutral", "avoid"}
class LLMJSONParseError(RuntimeError):
    def __init__(
        self,
        message: str,
        *,
        item: Dict[str, Any],
        last_response: Optional[str],
        attempts: int,
    ):
        super().__init__(message)
        self.item = item
        self.last_response = last_response
        self.attempts = attempts


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _clamp_float(value: Any, default: float = 0.5) -> float:
    try:
        parsed = float(value)
    except Exception:
        parsed = default
    return max(0.0, min(1.0, parsed))


def _machine_profile_to_text(profile: Optional[Dict[str, Any]]) -> str:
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


def _candidate_values_from_item(item: Dict[str, Any]) -> List[Any]:
    values: List[Any] = []
    search_space = item.get("search_space") if isinstance(item.get("search_space"), dict) else {}
    variable_type = str(search_space.get("variable_type") or item.get("type") or "").lower()
    options = search_space.get("options") if isinstance(search_space.get("options"), list) else []

    def add(value: Any):
        if value in values:
            return
        if value is None and variable_type not in {"flag", "boolean"}:
            return
        values.append(value)

    if variable_type in {"flag", "boolean"}:
        add(True)
        add(False)

    for option in options[:8]:
        add(option)

    add(item.get("recommended_value"))
    add(item.get("default_value"))

    range_obj = search_space.get("range") if isinstance(search_space.get("range"), dict) else {}
    if variable_type == "integer" and range_obj:
        min_value = range_obj.get("min")
        max_value = range_obj.get("max")
        step = range_obj.get("step")
        add(min_value)
        add(max_value)
        if isinstance(min_value, (int, float)) and isinstance(max_value, (int, float)):
            midpoint = (float(min_value) + float(max_value)) / 2.0
            if isinstance(step, (int, float)) and step not in {0, 0.0}:
                midpoint = round(midpoint / float(step)) * float(step)
                if isinstance(step, int) and isinstance(min_value, int) and isinstance(max_value, int):
                    midpoint = int(midpoint)
            add(midpoint)

    return values[:6]


class BaseParamRecommender:
    def __init__(
        self,
        model_name: str = "llama-3.3-70b",
        prompt_file: str = "recommend_prompt.txt",
        param_type: str = "boot",
    ):
        self.llm_client = LLMClient(model_name)
        self.model_name = model_name
        self.param_type = param_type
        self.prompt_template = ""
        self._load_prompt_template(prompt_file)

    def _load_prompt_template(self, filename: str):
        current_dir = Path(__file__).resolve().parent
        prompts_dir = current_dir.parent / "prompts"

        if filename == "recommend_prompt.txt":
            registry_path = prompts_dir / "prompt_recommend.py"
            if registry_path.exists():
                try:
                    spec = importlib.util.spec_from_file_location("prompt_recommend", str(registry_path))
                    module = importlib.util.module_from_spec(spec)
                    assert spec and spec.loader
                    spec.loader.exec_module(module)
                    get_prompt = getattr(module, "get_recommend_prompt", None)
                    if callable(get_prompt):
                        self.prompt_template = get_prompt()
                        return
                except Exception as exc:
                    print(f"[Warn] Failed loading recommend prompt from prompt_recommend.py: {exc}; fallback to txt.")

        prompt_path = prompts_dir / filename
        if not prompt_path.exists():
            raise FileNotFoundError(f"Prompt file not found: {prompt_path}")
        with open(prompt_path, "r", encoding="utf-8") as handle:
            self.prompt_template = handle.read()

    def _load_json(self, file_path: Path) -> Any:
        with open(file_path, "r", encoding="utf-8") as handle:
            return json.load(handle)

    def _save_json(self, data: Any, output_path: Path):
        output_path = Path(output_path)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        with open(output_path, "w", encoding="utf-8") as handle:
            json.dump(data, handle, indent=2, ensure_ascii=False)
        print(f"[Success] Data saved to {output_path}")

    def _extract_json_from_response_with_status(self, content: str) -> Tuple[bool, Any]:
        if not content:
            return False, {}

        json_match = re.search(r"```(?:json)?\s*(.*?)\s*```", content, re.DOTALL)
        if json_match:
            content = json_match.group(1)

        content = re.sub(r",\s*([\]}])", r"\1", content)

        try:
            return True, json.loads(content)
        except json.JSONDecodeError:
            pass

        try:
            start = content.find("{")
            end = content.rfind("}") + 1
            if start != -1 and end > start:
                return True, json.loads(content[start:end])
        except Exception:
            pass

        return False, {}

    def _load_baseline_reference(self, baseline_path: Optional[str]) -> Dict[str, Any]:
        if not baseline_path:
            return {}
        path = Path(baseline_path)
        if not path.exists():
            return {}
        raw = self._load_json(path)
        if not isinstance(raw, dict):
            return {}
        return {
            "final_mean_vector": raw.get("final_mean_vector", {}),
            "metric_confidence": raw.get("metric_confidence", {}),
            "n_samples": raw.get("n_samples"),
        }

    def _metrics_text(self) -> str:
        return json.dumps(DEFAULT_OS_CAPABILITIES_TARGETS.get("metrics", []), ensure_ascii=False, indent=2)

    def _generate_prompt(
        self,
        item: Dict[str, Any],
        tuning_goal: str,
        target_machine_text: str,
        baseline_text: str,
    ) -> str:
        prompt = self.prompt_template
        prompt = prompt.replace("{param_type}", self.param_type)
        prompt = prompt.replace("{tuning_goal}", tuning_goal)
        prompt = prompt.replace("{metrics}", self._metrics_text())
        prompt = prompt.replace("{target_machine}", target_machine_text)
        prompt = prompt.replace("{baseline}", baseline_text)
        prompt = prompt.replace("{param_json}", json.dumps(item, ensure_ascii=False, indent=2))
        return prompt

    def _fallback_recommendation(self, item: Dict[str, Any]) -> Dict[str, Any]:
        candidate_values = _candidate_values_from_item(item)
        value_priors: List[Dict[str, Any]] = []
        for index, value in enumerate(candidate_values):
            weight = max(0.15, 1.0 - (0.3 * index))
            value_priors.append(
                {
                    "value": value,
                    "weight": round(weight, 3),
                    "reason": "fallback performance prior from search_space/recommended/default",
                }
            )

        confidence_hint = _clamp_float(item.get("confidence"), default=0.55)
        requires_explicit_set = item.get("requires_explicit_set")
        default_value = item.get("default_value")
        recommended_value = item.get("recommended_value")
        action = "prefer" if requires_explicit_set is True else "neutral"
        if recommended_value is not None and default_value is not None and recommended_value != default_value:
            action = "prefer"
        priority = 0.75 if action == "prefer" else 0.35

        return {
            "name": item.get("name"),
            "recommended_action": action,
            "priority": priority,
            "confidence": confidence_hint,
            "performance_summary": "fallback performance prior derived from structured search space",
            "risk_tradeoff": "caution",
            "value_priors": value_priors[:3],
            "source": "fallback",
        }

    def _normalize_value_priors(self, item: Dict[str, Any], raw_priors: Any) -> List[Dict[str, Any]]:
        normalized: List[Dict[str, Any]] = []
        if isinstance(raw_priors, list):
            for entry in raw_priors:
                if not isinstance(entry, dict):
                    continue
                if "value" not in entry:
                    continue
                normalized.append(
                    {
                        "value": entry.get("value"),
                        "weight": _clamp_float(entry.get("weight"), default=0.5),
                        "reason": str(entry.get("reason") or "").strip(),
                    }
                )

        if normalized:
            normalized.sort(key=lambda entry: entry["weight"], reverse=True)
            return normalized[:3]

        return self._fallback_recommendation(item).get("value_priors", [])

    def _normalize_recommendation(self, item: Dict[str, Any], parsed: Dict[str, Any]) -> Dict[str, Any]:
        fallback = self._fallback_recommendation(item)
        action = str(parsed.get("recommended_action") or fallback.get("recommended_action") or "neutral").strip().lower()
        if action not in VALID_ACTIONS:
            action = "neutral"

        value_priors = self._normalize_value_priors(item, parsed.get("value_priors"))
        risk_tradeoff = str(parsed.get("risk_tradeoff") or fallback.get("risk_tradeoff") or "caution").strip().lower()
        if risk_tradeoff not in {"acceptable", "caution", "avoid"}:
            risk_tradeoff = "caution"
        recommendation = {
            "name": parsed.get("name") or item.get("name"),
            "recommended_action": action,
            "priority": _clamp_float(parsed.get("priority"), default=float(fallback.get("priority", 0.5))),
            "confidence": _clamp_float(parsed.get("confidence"), default=float(fallback.get("confidence", 0.5))),
            "performance_summary": str(parsed.get("performance_summary") or parsed.get("summary") or fallback.get("performance_summary") or "").strip(),
            "risk_tradeoff": risk_tradeoff,
            "value_priors": value_priors,
            "source": "llm",
        }
        return recommendation

    def _compact_item_for_report(self, item: Dict[str, Any], recommendation: Dict[str, Any]) -> Dict[str, Any]:
        return {
            "name": item.get("name"),
            "type": item.get("type"),
            "risk": item.get("risk"),
            "default_value": item.get("default_value"),
            "llm_recommendation": recommendation,
        }

    def _recommend_one_item(
        self,
        item: Dict[str, Any],
        tuning_goal: str,
        target_machine_text: str,
        baseline_text: str,
        *,
        max_attempts: int = 6,
    ) -> Dict[str, Any]:
        prompt = self._generate_prompt(item, tuning_goal, target_machine_text, baseline_text)
        attempt = 0
        last_response: Optional[str] = None

        while attempt < max_attempts:
            attempt += 1
            messages = [{"role": "user", "content": prompt}]
            if attempt > 1:
                repair_hint = "你上次回复无法解析为 JSON。请只输出一个合法 JSON object，并保持既定 schema。"
                if last_response:
                    repair_hint += (
                        "\n上次原文:\n<<<RAW_START>>>\n"
                        f"{last_response}\n"
                        "<<<RAW_END>>>"
                    )
                messages.append({"role": "user", "content": repair_hint})

            response = self.llm_client.chat(messages, temperature=0.0, max_tokens=2048, force_json=True)
            if not response:
                time.sleep(1)
                continue
            last_response = response

            is_valid, parsed = self._extract_json_from_response_with_status(response)
            if not is_valid or not isinstance(parsed, dict):
                time.sleep(1)
                continue

            return self._normalize_recommendation(item, parsed)

        raise LLMJSONParseError(
            f"Recommend JSON parse failed after {max_attempts} attempts",
            item=item,
            last_response=last_response,
            attempts=max_attempts,
        )

    def recommend_params(
        self,
        source_path: str,
        output_path: str,
        tuning_goal: str,
        *,
        target_profile_path: Optional[str] = None,
        baseline_path: Optional[str] = None,
        batch_size: int = 8,
        max_items: Optional[int] = None,
        max_attempts: int = 6,
    ):
        source = Path(source_path)
        if not source.exists():
            raise FileNotFoundError(f"Source file not found: {source}")
        if batch_size <= 0:
            raise ValueError("batch_size must be > 0")

        raw_data = self._load_json(source)
        if isinstance(raw_data, list):
            items = raw_data
        elif isinstance(raw_data, dict):
            items = []
            for key, value in raw_data.items():
                item = value if isinstance(value, dict) else {"value": value}
                if "name" not in item:
                    item["name"] = key
                items.append(item)
        else:
            raise ValueError(f"Unsupported data format in {source}")

        if max_items:
            items = items[:max_items]

        profile_collector = TargetMachineProfileCollector()
        resolved_profile_path = Path(target_profile_path) if target_profile_path else profile_collector.default_inventory_path
        target_profile = profile_collector.ensure_profile(
            resolved_profile_path,
            refresh=False,
            prefer_remote=True,
            require_remote=False,
        )
        target_machine_text = _machine_profile_to_text(target_profile)

        baseline_reference = self._load_baseline_reference(baseline_path)
        baseline_text = json.dumps(baseline_reference, ensure_ascii=False, indent=2) if baseline_reference else "{}"

        enriched_items: List[Dict[str, Any]] = []
        failed_items: List[Dict[str, Any]] = []

        def run_one(item: Dict[str, Any]) -> Dict[str, Any]:
            try:
                recommendation = self._recommend_one_item(
                    item,
                    tuning_goal,
                    target_machine_text,
                    baseline_text,
                    max_attempts=max_attempts,
                )
            except Exception as exc:
                recommendation = self._fallback_recommendation(item)
                recommendation["fallback_reason"] = str(exc)
                failed_items.append(
                    {
                        "name": item.get("name"),
                        "error": str(exc),
                    }
                )
            return self._compact_item_for_report(item, recommendation)

        print(
            f"Starting recommendation generation for {len(items)} items with model {self.model_name} "
            f"(concurrency={batch_size}, per_prompt_items=1)..."
        )

        if batch_size == 1:
            for index, item in enumerate(items, start=1):
                enriched_items.append(run_one(item))
                if index % 20 == 0 or index == len(items):
                    print(f"Progress: {index}/{len(items)} items finished")
                time.sleep(1)
        else:
            with ThreadPoolExecutor(max_workers=batch_size) as executor:
                future_to_index = {
                    executor.submit(run_one, item): index
                    for index, item in enumerate(items, start=1)
                }
                completed = 0
                for future in as_completed(future_to_index):
                    completed += 1
                    enriched_items.append(future.result())
                    if completed % 20 == 0 or completed == len(items):
                        print(f"Progress: {completed}/{len(items)} items finished")

        enriched_items.sort(key=lambda item: str(item.get("name") or ""))

        report = {
            "schema_version": 1,
            "generated_at": _utc_now_iso(),
            "model_name": self.model_name,
            "param_type": self.param_type,
            "source_path": str(source),
            "target_profile_path": str(resolved_profile_path),
            "baseline_path": str(baseline_path) if baseline_path else None,
            "tuning_goal": tuning_goal,
            "metrics": DEFAULT_OS_CAPABILITIES_TARGETS.get("metrics", []),
            "num_items": len(enriched_items),
            "num_fallback_items": len(failed_items),
            "items": enriched_items,
        }
        self._save_json(report, Path(output_path))

        if failed_items:
            failed_out = Path(output_path).with_suffix(".failed_items.json")
            self._save_json(failed_items, failed_out)
            print(f"[Warn] {len(failed_items)} items used fallback recommendation; details saved to {failed_out}")

        print("Recommendation generation complete.")


class BootParamRecommender(BaseParamRecommender):
    def __init__(self, model_name: str = "llama-3.3-70b"):
        super().__init__(model_name=model_name, prompt_file="recommend_prompt.txt", param_type="boot")
