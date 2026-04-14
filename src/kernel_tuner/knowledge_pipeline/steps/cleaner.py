import json
import re
import time
import importlib.util
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import List, Dict, Any, Optional, Tuple

# Use relative import for package usage, fallback for direct execution
from ..core.llm_client import LLMClient


class LLMJSONParseError(RuntimeError):
    def __init__(
        self,
        message: str,
        *,
        params_batch: List[Dict[str, Any]],
        last_response: Optional[str],
        attempts: int,
    ):
        super().__init__(message)
        self.params_batch = params_batch
        self.last_response = last_response
        self.attempts = attempts

class BaseParamCleaner:
    def __init__(self, model_name="llama-3.3-70b", prompt_file: str = None):
        self.llm_client = LLMClient(model_name)
        self.model_name = model_name
        self.prompt_template = ""
        if prompt_file:
            self._load_prompt_template(prompt_file)

    def _load_prompt_template(self, filename: str):
        # Prefer Python prompt registry for decoupling, fallback to txt.
        current_dir = Path(__file__).resolve().parent
        prompts_dir = current_dir.parent / "prompts"

        registry_path = prompts_dir / "prompt_clean.py"
        prompt_key_map = {
            "boot_prompt.txt": "boot",
            "sysctl_prompt.txt": "sysctl",
            "sysfs_prompt.txt": "sysfs",
        }
        prompt_key = prompt_key_map.get(filename)

        if prompt_key and registry_path.exists():
            try:
                spec = importlib.util.spec_from_file_location("prompt_clean", str(registry_path))
                module = importlib.util.module_from_spec(spec)
                assert spec and spec.loader
                spec.loader.exec_module(module)
                # Prefer the new filtering prompt API; keep backward compatibility.
                get_prompt = getattr(module, "get_filtering_prompt", None) or getattr(module, "get_clean_prompt", None)
                if callable(get_prompt):
                    self.prompt_template = get_prompt(prompt_key)
                    return
            except Exception as e:
                print(f"[Warn] Failed loading prompt from prompt_clean.py: {e}; fallback to txt.")

        prompt_path = prompts_dir / filename
        
        if not prompt_path.exists():
            raise FileNotFoundError(f"Prompt file not found: {prompt_path}")
            
        with open(prompt_path, 'r', encoding='utf-8') as f:
            self.prompt_template = f.read()

    def _load_json(self, file_path: Path) -> Any:
        with open(file_path, 'r', encoding='utf-8') as f:
            return json.load(f)

    def _save_json(self, data: Any, output_path: Path):
        output_path = Path(output_path)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        with open(output_path, 'w', encoding='utf-8') as f:
            json.dump(data, f, indent=4, ensure_ascii=False)
        print(f"[Success] Data saved to {output_path}")

    def _extract_json_from_response(self, content: str) -> Dict[str, Any]:
        """
        Extract JSON object or list from LLM response text.
        Handles markdown code blocks and common formatting issues.
        """
        if not content:
            return {}
            
        # Try to find JSON in markdown code blocks
        json_match = re.search(r"```(?:json)?\s*(.*?)\s*```", content, re.DOTALL)
        if json_match:
            content = json_match.group(1)
        
        # Clean up some common trailing comma issues before parsing
        content = re.sub(r",\s*([\]}])", r"\1", content)
        
        try:
            return json.loads(content)
        except json.JSONDecodeError as e:
            print(f"[Warning] Failed to parse JSON directly: {e}")
            # Fallback: try to find the largest bracketed block
            try:
                start = content.find('{')
                end = content.rfind('}') + 1
                if start != -1 and end != 0:
                    return json.loads(content[start:end])
                
                start_list = content.find('[')
                end_list = content.rfind(']') + 1
                if start_list != -1 and end_list != 0:
                    return json.loads(content[start_list:end_list])
            except:
                pass
            
            print(f"[Error] totally failed to extract JSON from content snippet: {content[:100]}...")
            return {}

    def _extract_json_from_response_with_status(self, content: str) -> Tuple[bool, Any]:
        """Return (is_valid_json, parsed_json)."""
        if not content:
            return False, {}

        # Try markdown code block extraction first
        json_match = re.search(r"```(?:json)?\s*(.*?)\s*```", content, re.DOTALL)
        if json_match:
            content = json_match.group(1)

        content = re.sub(r",\s*([\]}])", r"\1", content)

        try:
            return True, json.loads(content)
        except json.JSONDecodeError:
            pass

        # Fallback: largest object block
        try:
            start = content.find('{')
            end = content.rfind('}') + 1
            if start != -1 and end != 0:
                return True, json.loads(content[start:end])
        except Exception:
            pass

        # Fallback: largest list block
        try:
            start_list = content.find('[')
            end_list = content.rfind(']') + 1
            if start_list != -1 and end_list != 0:
                return True, json.loads(content[start_list:end_list])
        except Exception:
            pass

        return False, {}

    def _generate_prompt(self, params_batch: List[Dict[str, Any]]) -> str:
        if not self.prompt_template:
            raise ValueError("Prompt template not loaded.")
        
        params_json_str = json.dumps(params_batch, indent=2)
        # Check if template expects 'params'
        if "{params}" in self.prompt_template:
            return self.prompt_template.replace("{params}", params_json_str)
        else:
            # Fallback if no placeholder
            return f"{self.prompt_template}\n\nInput Data:\n{params_json_str}"

    def _convert_batch_result_to_dict(self, batch_result: Any) -> Dict[str, Any]:
        result_dict: Dict[str, Any] = {}
        if isinstance(batch_result, dict):
            result_dict.update(batch_result)
        elif isinstance(batch_result, list):
            for item in batch_result:
                if isinstance(item, dict) and "name" in item:
                    result_dict[item["name"]] = item
        return result_dict

    def _build_source_index(self, items: List[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
        index: Dict[str, Dict[str, Any]] = {}
        for item in items:
            if not isinstance(item, dict):
                continue
            name = item.get("name")
            path = item.get("path")
            if name:
                index[str(name)] = item
            if path:
                index[str(path)] = item
        return index

    def _augment_with_filtering_fields(
        self,
        cleaned_results: Dict[str, Any],
        source_items: List[Dict[str, Any]],
    ) -> Dict[str, Any]:
        """Merge LLM filtering tags into original source records for downstream stages."""
        source_index = self._build_source_index(source_items)

        required_fields: Dict[str, Any] = {
            "category": "Other",
            "arch_dependency": "independent",
            "is_debug_tool": False,
            "is_log_control": False,
            "hardware_exclusive": None,
            "is_desktop_media_cruft": False,
            "workload_bias": "neutral",
            "is_legacy_or_compat": False,
            "is_container_safe": None,
            "tags": [],
            "notes": None,
        }

        normalized_results: Dict[str, Any] = {}

        for key, item in cleaned_results.items():
            if not isinstance(item, dict):
                continue

            src = source_index.get(str(key), {})

            merged: Dict[str, Any] = dict(src) if isinstance(src, dict) else {}
            merged.update(item)

            # Ensure required filtering schema fields are always present.
            for field, default_value in required_fields.items():
                merged.setdefault(field, default_value)

            if "generated_tags" not in merged or not isinstance(merged.get("generated_tags"), list):
                merged["generated_tags"] = []

            # Normalize tags to lowercase list and auto-append blacklist_hit when needed.
            tags = merged.get("tags", [])
            if not isinstance(tags, list):
                tags = []
            tags = [str(t).strip().lower() for t in tags if str(t).strip()]

            name_blob = str(merged.get("name") or key).lower()
            blacklist_keywords = ["debug_layer", "bttv", "joy", "mouse", "keyboard", "sound", "snd", "drm", "backlight", "acpi_osi"]
            if any(k in name_blob for k in blacklist_keywords) and "blacklist_hit" not in tags:
                tags.append("blacklist_hit")

            merged["tags"] = tags
            normalized_results[str(key)] = merged

        return normalized_results

    def _process_one_prompt_batch(
        self,
        params_batch: List[Dict[str, Any]],
        *,
        max_attempts: int = 12,
        temperature: float = 0.0,
        force_json: bool = True,
    ) -> Dict[str, Any]:
        prompt = self._generate_prompt(params_batch)
        attempt = 0
        last_response: Optional[str] = None

        while attempt < max_attempts:
            attempt += 1
            messages = [{"role": "user", "content": prompt}]
            if attempt > 1:
                repair_hint = (
                    "你上一次回复未能被解析为 JSON。现在请执行‘JSON 修复’：\n"
                    "- 只输出一个合法 JSON（不要 markdown/解释/多余文字）。\n"
                    "- 顶层必须是 JSON object，且必须包含本次输入里的所有 key（不能丢 key；字段不确定可填 null）。\n"
                    "- 不要使用单引号；字符串必须双引号；不能有 trailing comma。\n"
                )
                if last_response:
                    repair_hint += (
                        "\n下面是你上次输出的原文（请仅基于它修复为合法 JSON）：\n"
                        "<<<RAW_START>>>\n"
                        f"{last_response}\n"
                        "<<<RAW_END>>>\n"
                    )
                messages.append({"role": "user", "content": repair_hint})

            response = self.llm_client.chat(
                messages,
                temperature=temperature,
                max_tokens=4096,
                force_json=force_json,
            )
            if not response:
                print(f"[Warning] Empty LLM response on attempt {attempt}, retrying...")
                time.sleep(1)
                continue

            last_response = response

            is_valid, batch_result = self._extract_json_from_response_with_status(response)
            if is_valid:
                return self._convert_batch_result_to_dict(batch_result)

            print(f"[Warning] JSON parse failed on attempt {attempt}, retrying this request...")
            time.sleep(1)

        raise LLMJSONParseError(
            f"JSON parse failed after {max_attempts} attempts",
            params_batch=params_batch,
            last_response=last_response,
            attempts=max_attempts,
        )

    def clean_params(
        self,
        source_path: str,
        output_path: str,
        batch_size: int = 10,
        max_items: Optional[int] = None,
        prompt_batch_size: int = 1,
    ):
        """
        Generic cleaning method for any parameter type.

        Args:
            source_path: Input json path.
            output_path: Output json path.
            batch_size: Max concurrent requests.
            max_items: Optional cap of items to process.
            prompt_batch_size: How many items to put in one LLM prompt.
        """
        source_path = Path(source_path)
        if not source_path.exists():
            print(f"[Error] Source file not found: {source_path}")
            return

        if batch_size <= 0:
            raise ValueError("batch_size must be > 0")
        if prompt_batch_size <= 0:
            raise ValueError("prompt_batch_size must be > 0")

        print(f"Loading raw data from {source_path}...")
        raw_data = self._load_json(source_path)
        
        # Handle different input structures (list vs dict)
        if isinstance(raw_data, dict):
            # If it's a dict, convert to list of items with name embedded
            items_to_process = []
            for k, v in raw_data.items():
                item = v if isinstance(v, dict) else {"value": v}
                item["name"] = k
                items_to_process.append(item)
        elif isinstance(raw_data, list):
            items_to_process = raw_data
        else:
            print(f"[Error] Unknown data format in {source_path}")
            return

        if max_items:
            items_to_process = items_to_process[:max_items]

        cleaned_results = {}
        failed_batches: List[Dict[str, Any]] = []
        total = len(items_to_process)
        prompt_batches = [
            items_to_process[i:i+prompt_batch_size]
            for i in range(0, total, prompt_batch_size)
        ]
        total_prompt_batches = len(prompt_batches)
        
        print(
            f"Starting cleaning process for {total} items with model {self.model_name} "
            f"(concurrency={batch_size}, prompt_batch_size={prompt_batch_size})..."
        )

        if total_prompt_batches == 0:
            self._save_json(cleaned_results, output_path)
            print("Cleaning complete. No items to process.")
            return

        if batch_size == 1:
            for idx, batch in enumerate(prompt_batches, start=1):
                print(f"Processing request {idx}/{total_prompt_batches} ({len(batch)} items)...")
                try:
                    cleaned_results.update(self._process_one_prompt_batch(batch))
                    time.sleep(1)
                except LLMJSONParseError as e:
                    failed_batches.append(
                        {
                            "request_index": idx,
                            "attempts": e.attempts,
                            "batch": e.params_batch,
                            "last_response": e.last_response,
                        }
                    )
                except Exception as e:
                    print(f"[Error] Request processing failed: {e}")
                    continue
        else:
            with ThreadPoolExecutor(max_workers=batch_size) as executor:
                future_to_index = {
                    executor.submit(self._process_one_prompt_batch, batch): idx
                    for idx, batch in enumerate(prompt_batches, start=1)
                }
                completed = 0
                for future in as_completed(future_to_index):
                    idx = future_to_index[future]
                    completed += 1
                    try:
                        cleaned_results.update(future.result())
                    except LLMJSONParseError as e:
                        failed_batches.append(
                            {
                                "request_index": idx,
                                "attempts": e.attempts,
                                "batch": e.params_batch,
                                "last_response": e.last_response,
                            }
                        )
                    except Exception as e:
                        print(f"[Error] Request {idx} failed: {e}")
                    if completed % 10 == 0 or completed == total_prompt_batches:
                        print(f"Progress: {completed}/{total_prompt_batches} requests finished")

        if failed_batches:
            failed_path = Path(output_path)
            failed_out = failed_path.with_suffix(".failed_batches.json")
            self._save_json(failed_batches, failed_out)
            print(
                f"[Warn] {len(failed_batches)}/{total_prompt_batches} requests failed JSON parsing; "
                f"details saved to {failed_out}"
            )

        cleaned_results = self._augment_with_filtering_fields(cleaned_results, items_to_process)

        # Save results
        self._save_json(cleaned_results, output_path)
        print(f"Cleaning complete. Processed {len(cleaned_results)}/{total} items.")


class BootParamCleaner(BaseParamCleaner):
    def __init__(self, model_name="llama-3.3-70b"):
        super().__init__(model_name, prompt_file="boot_prompt.txt")

class SysParamCleaner(BaseParamCleaner):
    def __init__(self, model_name="llama-3.3-70b", param_type="sysctl"):
        prompt_file = "sysctl_prompt.txt" if param_type == "sysctl" else "sysfs_prompt.txt"
        super().__init__(model_name, prompt_file=prompt_file)

if __name__ == "__main__":
    # Test execution is handled by scripts/clean_params_v2.py usually
    print("Cleaner classes ready.")
