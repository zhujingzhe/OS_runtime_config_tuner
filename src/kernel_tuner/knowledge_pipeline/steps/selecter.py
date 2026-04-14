import json
import re
import time
import importlib.util
from pathlib import Path
from typing import List, Dict, Any, Optional, Tuple


from ..core.llm_client import LLMClient
from .target_machine_profile import TargetMachineProfileCollector
from ...utils.search_space_overrides import apply_boot_search_override, load_boot_search_overrides
from .selecter_filters import (
	coarse_filter_by_irrelevant_tags,
	coarse_filter_by_tags,
	hard_filter_by_machine_profile,
	hard_filter_irrelevant_configs,
)
from .selecter_docs import inject_sysctl_doc_descriptions
from .selecter_executor import enrich_search_spaces, run_selection_batches
from .selecter_prompting import generate_search_space_prompt, generate_select_prompt
from .selecter_shared import (
	BOOT_SEARCH_SPACE_HARD_CONTROLS,
	lower_set,
	machine_profile_to_text,
	summarize_tags,
	tag_summary_to_text,
)

_lower_set = lower_set
_summarize_tags = summarize_tags
_tag_summary_to_text = tag_summary_to_text
_machine_profile_to_text = machine_profile_to_text


class LLMJSONParseError(RuntimeError):
	# 初始化 JSON 解析异常对象，记录失败批次和上下文信息。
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





class BaseParamSelecter:
	# 初始化选择器，创建 LLM 客户端并加载提示词模板。
	def __init__(
		self,
		model_name: str = "llama-3.3-70b",
		prompt_file: str = "select_prompt.txt",
		param_type: str = "sysctl",
	):
		self.llm_client = LLMClient(model_name)
		self.model_name = model_name
		self.param_type = param_type
		self.prompt_template = ""
		self._active_boot_search_overrides: Dict[str, Dict[str, Any]] = {}
		self._load_prompt_template(prompt_file)

	# 按优先级加载提示词：先 Python 注册表，失败后回退到 txt 文件。
	def _load_prompt_template(self, filename: str):
		current_dir = Path(__file__).resolve().parent
		prompts_dir = current_dir.parent / "prompts"

		# Prefer Python prompt registry for decoupling.
		if filename == "select_prompt.txt":
			registry_path = prompts_dir / "promp_select.py"
			if registry_path.exists():
				try:
					spec = importlib.util.spec_from_file_location("promp_select", str(registry_path))
					module = importlib.util.module_from_spec(spec)
					assert spec and spec.loader
					spec.loader.exec_module(module)
					get_prompt = getattr(module, "get_select_prompt", None)
					if callable(get_prompt):
						self.prompt_template = get_prompt()
						return
				except Exception as e:
					print(f"[Warn] Failed loading select prompt from promp_select.py: {e}; fallback to txt.")

		prompt_path = prompts_dir / filename
		if not prompt_path.exists():
			raise FileNotFoundError(f"Prompt file not found: {prompt_path}")
		with open(prompt_path, "r", encoding="utf-8") as f:
			self.prompt_template = f.read()

	# 读取 JSON 文件并返回 Python 对象。
	def _load_json(self, file_path: Path) -> Any:
		with open(file_path, "r", encoding="utf-8") as f:
			return json.load(f)

	# 将 Python 对象保存为 JSON 文件并自动创建目录。
	def _save_json(self, data: Any, output_path: Path):
		output_path = Path(output_path)
		output_path.parent.mkdir(parents=True, exist_ok=True)
		with open(output_path, "w", encoding="utf-8") as f:
			json.dump(data, f, indent=4, ensure_ascii=False)
		print(f"[Success] Data saved to {output_path}")

	# 从 LLM 回复中尽量提取并解析 JSON（兼容代码块与脏格式）。
	def _extract_json_from_response(self, content: str) -> Dict[str, Any]:
		if not content:
			return {}

		json_match = re.search(r"```(?:json)?\s*(.*?)\s*```", content, re.DOTALL)
		if json_match:
			content = json_match.group(1)

		content = re.sub(r",\s*([\]}])", r"\1", content)

		try:
			return json.loads(content)
		except json.JSONDecodeError:
			start = content.find("{")
			end = content.rfind("}") + 1
			if start != -1 and end > start:
				try:
					return json.loads(content[start:end])
				except Exception:
					pass

		print(f"[Warning] Failed to parse JSON from response snippet: {content[:120]}...")
		return {}

	# 从 LLM 回复中提取 JSON，并显式返回解析是否成功状态。
	def _extract_json_from_response_with_status(self, content: str) -> Tuple[bool, Any]:
		"""Return (is_valid_json, parsed_json)."""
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

	# 生成正式筛选阶段的提示词，注入参数批次、目标与上下文信息。
	def _generate_prompt(
		self,
		params_batch: List[Dict[str, Any]],
		tuning_goal: str,
		tag_summary_text: Optional[str] = None,
		target_machine_text: Optional[str] = None,
	) -> str:
		return generate_select_prompt(
			self.param_type,
			tuning_goal,
			params_batch,
			self.prompt_template,
			tag_summary_text=tag_summary_text,
			target_machine_text=target_machine_text,
		)

	# 调用 LLM 推断“无关标签”，用于第一阶段粗筛降噪。
	def _infer_irrelevant_tags_with_llm(
		self,
		items: List[Dict[str, Any]],
		tuning_goal: str,
		*,
		max_attempts: int = 6,
		max_tag_candidates: int = 120,
		tag_summary: Optional[Dict[str, Any]] = None,
	) -> List[str]:
		"""Ask LLM to infer irrelevant tags for the current tuning goal."""
		summary = tag_summary or _summarize_tags(items, max_tags=max_tag_candidates)
		tag_candidates = summary.get("top_tags", [])[:max_tag_candidates]
		if not tag_candidates:
			return []

		tag_summary_text = _tag_summary_to_text(summary)

		prompt = (
			"你是一位 Linux 内核调优专家。\n"
			"任务：根据给定调优目标，识别‘无关标签’用于第一阶段粗筛。\n"
			"要求：\n"
			"1) 只选明显与目标无关的标签；\n"
			"2) 不要过于激进，宁可少删；\n"
			"3) 不要把 sched/net/tcp/vm/mm/page/numa/fs/vfs/shmem/irq/rcu/nohz 一类核心性能标签判为无关，除非有非常强理由。\n"
			"4) 只返回 JSON。\n\n"
			f"调优目标:\n{tuning_goal}\n\n"
			"运行时标签汇总:\n"
			f"{tag_summary_text}\n\n"
			"候选标签(含出现次数):\n"
			f"{json.dumps(tag_candidates, ensure_ascii=False)}\n\n"
			"输出格式：\n"
			"{\n"
			"  \"irrelevant_tags\": [\"tag1\", \"tag2\"],\n"
			"  \"notes\": \"简短说明\"\n"
			"}\n"
		)

		attempt = 0
		last_response: Optional[str] = None
		while attempt < max_attempts:
			attempt += 1
			messages = [{"role": "user", "content": prompt}]
			if attempt > 1:
				repair_hint = (
					"你上次回复无法解析为 JSON。请只输出合法 JSON object，键必须包含 irrelevant_tags。"
				)
				if last_response:
					repair_hint += (
						"\n上次原文:\n<<<RAW_START>>>\n"
						f"{last_response}\n"
						"<<<RAW_END>>>"
					)
				messages.append({"role": "user", "content": repair_hint})

			response = self.llm_client.chat(messages, temperature=0.0, max_tokens=1024, force_json=True)
			if not response:
				time.sleep(1)
				continue
			last_response = response

			is_valid, parsed = self._extract_json_from_response_with_status(response)
			if not is_valid or not isinstance(parsed, dict):
				time.sleep(1)
				continue

			irr = parsed.get("irrelevant_tags", [])
			if not isinstance(irr, list):
				irr = []
			return [str(t).strip().lower() for t in irr if str(t).strip()]

		return []

	# 根据无关标签执行粗筛，并记录每个参数被丢弃的原因。
	def _coarse_filter_by_irrelevant_tags(
		self,
		items: List[Dict[str, Any]],
		irrelevant_tags: List[str],
	) -> Tuple[List[Dict[str, Any]], Dict[str, str]]:
		kept: List[Dict[str, Any]] = []
		dropped: Dict[str, str] = {}
		irr_set = {t.lower() for t in irrelevant_tags}

		for item in items:
			name = item.get("name") or item.get("path") or "<unknown>"
			tags = _lower_set(item.get("tags")) | _lower_set(item.get("generated_tags"))

			if "blacklist_hit" in tags:
				dropped[str(name)] = "粗筛：命中 blacklist_hit"
				continue

			if irr_set and tags and (tags & irr_set):
				hit = sorted(tags & irr_set)
				dropped[str(name)] = f"粗筛：命中无关标签 {','.join(hit[:5])}"
				continue

			kept.append(item)

		return kept, dropped

	# 构造单参数搜索空间生成提示词，约束输出为严格 JSON。
	def _search_space_prompt(
		self,
		param_type: str,
		tuning_goal: str,
		item: Dict[str, Any],
		tag_summary_text: Optional[str] = None,
		target_machine_text: Optional[str] = None,
	) -> str:
		return generate_search_space_prompt(
			item,
			param_type,
			tuning_goal,
			tag_summary_text=tag_summary_text,
			target_machine_text=target_machine_text,
		)

	# 对 LLM 产出的 search_space 进行规范化，保证关键元信息可用。
	def _normalize_search_space(self, item: Dict[str, Any], search_space: Dict[str, Any]) -> Dict[str, Any]:
		ss = dict(search_space or {})
		vtype = str(ss.get("variable_type") or "").lower()
		param_name = str(item.get("name") or item.get("path") or "").strip().rstrip("=")

		if "default" not in ss:
			ss["default"] = item.get("recommended_value")

		if "options_exhaustive" not in ss:
			ss["options_exhaustive"] = False
		if "needs_search_confirmation" not in ss:
			ss["needs_search_confirmation"] = False
		if "search_confirmation_reason" not in ss:
			ss["search_confirmation_reason"] = None

		options = ss.get("options")
		if vtype in {"boolean", "enum"}:
			if not isinstance(options, list) or len(options) == 0:
				candidate_default = ss.get("default")
				if vtype == "boolean":
					ss["options"] = [0, 1]
				else:
					ss["options"] = [candidate_default] if candidate_default is not None else []
				ss["options_exhaustive"] = False
				ss["needs_search_confirmation"] = True
				ss["search_confirmation_reason"] = (
					ss.get("search_confirmation_reason")
					or "options not confidently enumerable from docs"
				)

		if vtype == "integer":
			range_obj = ss.get("range")
			if not isinstance(range_obj, dict) or not {"min", "max"}.issubset(range_obj.keys()):
				ss["needs_search_confirmation"] = True
				ss["search_confirmation_reason"] = (
					ss.get("search_confirmation_reason")
					or "integer range boundary/step uncertain"
				)

		control = BOOT_SEARCH_SPACE_HARD_CONTROLS.get(param_name)
		if control and vtype == "integer":
			range_obj = ss.get("range")
			if isinstance(range_obj, dict):
				max_limit = control.get("max")
				if isinstance(max_limit, (int, float)) and isinstance(range_obj.get("max"), (int, float)):
					range_obj["max"] = min(int(range_obj.get("max")), int(max_limit))
					if isinstance(range_obj.get("min"), (int, float)) and int(range_obj["min"]) > int(range_obj["max"]):
						range_obj["min"] = int(range_obj["max"])
				ss["range"] = range_obj
				ss["notes"] = ((ss.get("notes") or "") + f" | {control.get('reason')}").strip(" |")

		if ss.get("needs_search_confirmation") and not ss.get("search_confirmation_reason"):
			ss["search_confirmation_reason"] = "insufficient certainty; requires empirical search"

		if "notes" not in ss or not isinstance(ss.get("notes"), str):
			ss["notes"] = ""

		if self.param_type == "boot" and self._active_boot_search_overrides:
			item_with_ss = dict(item)
			item_with_ss["search_space"] = ss
			item_with_ss = apply_boot_search_override(item_with_ss, self._active_boot_search_overrides)
			ss = dict(item_with_ss.get("search_space") or ss)
			if "safe_range" in item_with_ss:
				item["safe_range"] = item_with_ss["safe_range"]
			if "recommended_value" in item_with_ss:
				item["recommended_value"] = item_with_ss["recommended_value"]

		return ss

	# 对一个参数批次执行正式 LLM 筛选，返回保留项及丢弃原因。
	def _process_one_prompt_batch(
		self,
		params_batch: List[Dict[str, Any]],
		tuning_goal: str,
		*,
		max_attempts: int = 10,
		temperature: float = 0.0,
		force_json: bool = True,
		tag_summary_text: Optional[str] = None,
		target_machine_text: Optional[str] = None,
	) -> Tuple[List[Dict[str, Any]], Dict[str, str]]:
		"""Formal selection via select_prompt.txt: returns kept_params + dropped_reasons."""
		if not params_batch:
			return [], {}

		prompt = self._generate_prompt(
			params_batch,
			tuning_goal,
			tag_summary_text=tag_summary_text,
			target_machine_text=target_machine_text,
		)
		attempt = 0
		last_response: Optional[str] = None

		while attempt < max_attempts:
			attempt += 1
			messages = [{"role": "user", "content": prompt}]
			if attempt > 1:
				repair_hint = (
					"你上一次回复未能被解析为 JSON。现在请只做 JSON 修复并输出合法 JSON：\n"
					"- 只能输出一个 JSON object（不能输出数组/markdown/解释）。\n"
					"- 必须包含 kept_params(数组) 和 dropped_reasons(对象) 两个键。\n"
					"- 字符串用双引号，不能有 trailing comma。\n"
				)
				if last_response:
					repair_hint += (
						"\n上次原文如下（请基于它修复）：\n"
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
				time.sleep(1)
				continue
			last_response = response

			is_valid, parsed = self._extract_json_from_response_with_status(response)
			if not is_valid or not isinstance(parsed, dict):
				print(f"[Warning] Select JSON parse failed on attempt {attempt}, retrying...")
				time.sleep(1)
				continue

			kept = parsed.get("kept_params", [])
			dropped = parsed.get("dropped_reasons", {})
			if not isinstance(kept, list):
				kept = []
			if not isinstance(dropped, dict):
				dropped = {}
			return kept, dropped

		raise LLMJSONParseError(
			f"Select JSON parse failed after {max_attempts} attempts",
			params_batch=params_batch,
			last_response=last_response,
			attempts=max_attempts,
		)

	# 对单个已保留参数补全 search_space，失败时写入兜底占位结构。
	def _enrich_one_search_space(
		self,
		item: Dict[str, Any],
		tuning_goal: str,
		*,
		max_attempts: int = 8,
		tag_summary_text: Optional[str] = None,
		target_machine_text: Optional[str] = None,
	) -> Dict[str, Any]:
		prompt = self._search_space_prompt(
			self.param_type,
			tuning_goal,
			item,
			tag_summary_text=tag_summary_text,
			target_machine_text=target_machine_text,
		)
		attempt = 0
		last_response: Optional[str] = None

		while attempt < max_attempts:
			attempt += 1
			messages = [{"role": "user", "content": prompt}]
			if attempt > 1:
				repair_hint = "你上次回复无法解析为 JSON。请只输出包含 search_space 键的合法 JSON object。"
				if last_response:
					repair_hint += (
						"\n上次原文:\n<<<RAW_START>>>\n"
						f"{last_response}\n"
						"<<<RAW_END>>>"
					)
				messages.append({"role": "user", "content": repair_hint})

			response = self.llm_client.chat(messages, temperature=0.0, max_tokens=1536, force_json=True)
			if not response:
				time.sleep(1)
				continue
			last_response = response

			is_valid, parsed = self._extract_json_from_response_with_status(response)
			if not is_valid or not isinstance(parsed, dict):
				time.sleep(1)
				continue

			search_space = parsed.get("search_space")
			if isinstance(search_space, dict):
				item["search_space"] = self._normalize_search_space(item, search_space)
				return item

		# fallback placeholder
		item["search_space"] = {
			"variable_type": "string",
			"options": None,
			"range": None,
			"distribution": None,
			"default": item.get("recommended_value"),
			"options_exhaustive": False,
			"needs_search_confirmation": True,
			"search_confirmation_reason": "search_space generation failed",
			"notes": "search_space generation failed; placeholder inserted",
		}
		return item

	# 在无 LLM 无关标签时，使用规则标签/关键词执行粗筛。
	def _coarse_filter_by_tags(
		self,
		items: List[Dict[str, Any]],
		*,
		allow_tags: List[str],
		allow_substrings: List[str],
		deny_tags: List[str],
	) -> Tuple[List[Dict[str, Any]], Dict[str, str]]:
		return coarse_filter_by_tags(items, allow_tags, allow_substrings, deny_tags)

	# 使用硬编码规则优先剔除与性能调优明显无关的配置项，并记录明细。
	def _hard_filter_irrelevant_configs(
		self,
		items: List[Dict[str, Any]],
	) -> Tuple[List[Dict[str, Any]], Dict[str, str], List[Dict[str, Any]]]:
		kept, dropped_items = hard_filter_irrelevant_configs(items, self.param_type)
		dropped_reasons = {
			str(d.get("name") or "<unknown>"): str(d.get("reason") or "hard_filter_irrelevant")
			for d in dropped_items
		}
		return kept, dropped_reasons, dropped_items

	# 基于目标机器画像做硬兼容性过滤（架构、厂商、拓扑、接口特性）。
	def _hard_filter_by_machine_profile(
		self,
		items: List[Dict[str, Any]],
		target_profile: Optional[Dict[str, Any]],
	) -> Tuple[List[Dict[str, Any]], Dict[str, str]]:
		return hard_filter_by_machine_profile(items, target_profile)

	# 执行完整参数选择流程：加载数据、过滤、LLM 精筛、补全搜索空间并落盘。
	def select_params(
		self,
		source_path: str,
		output_path: str,
		tuning_goal: str,
		dropped_log_path: Optional[str] = None,
		hardcoded_filtered_output_path: Optional[str] = None,
		enable_sysctl_doc_injection: bool = True,
		sysctl_doc_root: Optional[str] = None,
		sysctl_doc_max_chars: int = 420,
		batch_size: int = 8,
		prompt_batch_size: int = 5,
		max_items: Optional[int] = None,
		enable_hardcoded_irrelevant_filter: bool = True,
		enable_coarse_filter: bool = False,
		enable_llm_irrelevant_tag_prune: bool = False,
		target_profile_path: Optional[str] = None,
		refresh_target_profile: bool = False,
		prefer_remote_target_profile: bool = True,
		require_remote_target_profile: bool = True,
		enable_target_hard_filter: bool = True,
	):
		source_path = Path(source_path)
		if not source_path.exists():
			print(f"[Error] Source file not found: {source_path}")
			return

		if batch_size <= 0:
			raise ValueError("batch_size must be > 0")
		if prompt_batch_size <= 0:
			raise ValueError("prompt_batch_size must be > 0")

		print(f"Loading data from {source_path}...")
		raw_data = self._load_json(source_path)

		if isinstance(raw_data, list):
			items_to_process = raw_data
		elif isinstance(raw_data, dict):
			items_to_process = []
			for key, value in raw_data.items():
				item = value if isinstance(value, dict) else {"value": value}
				if "name" not in item:
					item["name"] = key
				items_to_process.append(item)
		else:
			print(f"[Error] Unsupported data format in {source_path}")
			return

		if max_items:
			items_to_process = items_to_process[:max_items]

		# Stage -2.5: inject kernel-doc descriptions for sysctl items
		if self.param_type == "sysctl" and enable_sysctl_doc_injection:
			items_to_process, doc_stats = inject_sysctl_doc_descriptions(
				items_to_process,
				docs_root=sysctl_doc_root,
				max_excerpt_chars=sysctl_doc_max_chars,
			)
			if doc_stats.get("enabled"):
				print(
					"Sysctl doc injection: "
					f"matched={doc_stats.get('matched', 0)}/{doc_stats.get('total', 0)}, "
					f"appended={doc_stats.get('description_appended', 0)}, "
					f"injected_only={doc_stats.get('description_injected_only', 0)}, "
					f"root={doc_stats.get('doc_root')}"
				)
			else:
				print(
					"[Warn] Sysctl doc injection skipped: "
					f"reason={doc_stats.get('reason', 'unknown')}, root={doc_stats.get('doc_root', '-') }"
				)

		# Stage -2: hardcoded irrelevant filter (before any machine/profile-aware filtering)
		hardcoded_dropped: Dict[str, str] = {}
		hardcoded_dropped_items: List[Dict[str, Any]] = []
		if enable_hardcoded_irrelevant_filter:
			before_hardcoded = len(items_to_process)
			items_to_process, hardcoded_dropped, hardcoded_dropped_items = self._hard_filter_irrelevant_configs(
				items_to_process
			)
			print(f"Hardcoded irrelevant filter: {before_hardcoded} -> {len(items_to_process)}")

		resolved_hardcoded_path = (
			Path(hardcoded_filtered_output_path)
			if hardcoded_filtered_output_path
			else Path(output_path).with_suffix(".hard_filtered.json")
		)
		self._save_json(hardcoded_dropped_items, resolved_hardcoded_path)
		print(f"Hardcoded filtered items saved: {resolved_hardcoded_path}")

		if self.param_type == "boot":
			self._active_boot_search_overrides = load_boot_search_overrides()
			if self._active_boot_search_overrides:
				print(f"Loaded boot search-space overrides: {len(self._active_boot_search_overrides)}")

		# Stage -1: load/collect target machine profile
		target_profile_collector = TargetMachineProfileCollector()
		resolved_profile_path = Path(target_profile_path) if target_profile_path else target_profile_collector.default_inventory_path
		target_profile = target_profile_collector.ensure_profile(
			resolved_profile_path,
			refresh=refresh_target_profile,
			prefer_remote=prefer_remote_target_profile,
			require_remote=require_remote_target_profile,
		)
		target_machine_text = _machine_profile_to_text(target_profile)
		print(
			"Target machine profile: "
			f"source={target_profile.get('source', 'unknown')}, "
			f"arch={target_profile.get('arch', {}).get('machine', 'unknown')}, "
			f"host={target_profile.get('host', 'unknown')}, "
			f"saved={resolved_profile_path}"
		)

		# Stage 0.5: hard filter by machine compatibility
		hard_dropped: Dict[str, str] = {}
		if enable_target_hard_filter:
			before_hard = len(items_to_process)
			items_to_process, hard_dropped = self._hard_filter_by_machine_profile(
				items_to_process,
				target_profile,
			)
			print(f"Target hard filter: {before_hard} -> {len(items_to_process)}")

		# Stage 0: runtime tag summary
		runtime_tag_summary = _summarize_tags(items_to_process)
		runtime_tag_summary_text = _tag_summary_to_text(runtime_tag_summary)
		print(
			"Tag summary: "
			f"items={runtime_tag_summary.get('total_items', 0)}, "
			f"with_tags={runtime_tag_summary.get('items_with_any_tag', 0)}, "
			f"unique_tags={runtime_tag_summary.get('unique_tag_count', 0)}"
		)

		# Stage 1: coarse filter by tags/keywords
		coarse_dropped: Dict[str, str] = {}
		if enable_coarse_filter:
			before = len(items_to_process)
			irrelevant_tags: List[str] = []
			if enable_llm_irrelevant_tag_prune:
				irrelevant_tags = self._infer_irrelevant_tags_with_llm(
					items_to_process,
					tuning_goal,
					tag_summary=runtime_tag_summary,
				)
				if irrelevant_tags:
					print(f"LLM irrelevant tags ({len(irrelevant_tags)}): {irrelevant_tags[:20]}")

			if irrelevant_tags:
				items_to_process, coarse_dropped = self._coarse_filter_by_irrelevant_tags(
					items_to_process,
					irrelevant_tags,
				)
			else:
				allow_tags = [
					"sched", "rcu", "idle", "huge", "slub", "slab", "page", "numa",
					"pci", "iommu", "net", "tcp", "cgroup", "psi", "isolation", "nohz",
				]
				allow_substrings = [
					"sched", "rcu", "nohz", "preempt", "vm.", "kernel.sched", "net.ipv4.tcp", "net.core",
					"fs.", "shmem", "dirty", "writeback", "dentry", "inode", "/sys/block",
					"/sys/devices/system/cpu", "/sys/kernel/mm", "cpufreq", "policy", "queue", "scheduler",
				]
				deny_tags = ["blacklist_hit"]
				items_to_process, coarse_dropped = self._coarse_filter_by_tags(
					items_to_process,
					allow_tags=allow_tags,
					allow_substrings=allow_substrings,
					deny_tags=deny_tags,
				)
			print(f"Coarse filter: {before} -> {len(items_to_process)}")

		total = len(items_to_process)
		if total == 0:
			self._save_json([], output_path)
			if dropped_log_path:
				self._save_json({}, dropped_log_path)
			print("Selection complete. No items to process.")
			return

		# Stage 2: formal selection via select prompt
		prompt_batch_count_est = (total + prompt_batch_size - 1) // prompt_batch_size

		print(
			f"Starting selection for {total} items with model {self.model_name} "
			f"(concurrency={batch_size}, prompt_batch_size={prompt_batch_size}, requests={prompt_batch_count_est})..."
		)

		final_kept_params, batch_dropped_reasons, failed_batches, prompt_batch_count = run_selection_batches(
			items_to_process,
			tuning_goal,
			batch_size,
			prompt_batch_size,
			self._process_one_prompt_batch,
			LLMJSONParseError,
			tag_summary_text=runtime_tag_summary_text,
			target_machine_text=target_machine_text,
		)

		all_dropped_reasons: Dict[str, str] = {}
		all_dropped_reasons.update(hardcoded_dropped)
		all_dropped_reasons.update(hard_dropped)
		all_dropped_reasons.update(coarse_dropped)
		all_dropped_reasons.update(batch_dropped_reasons)

		# Stage 3: build search_space per kept item
		enriched_kept_params = enrich_search_spaces(
			final_kept_params,
			tuning_goal,
			self._enrich_one_search_space,
			tag_summary_text=runtime_tag_summary_text,
			target_machine_text=target_machine_text,
		)

		self._save_json(enriched_kept_params, output_path)
		if dropped_log_path:
			self._save_json(all_dropped_reasons, dropped_log_path)

		if failed_batches:
			failed_path = Path(output_path)
			failed_out = failed_path.with_suffix(".failed_batches.json")
			self._save_json(failed_batches, failed_out)
			print(f"[Warn] {len(failed_batches)}/{prompt_batch_count} requests failed; details saved to {failed_out}")

		print("Selection complete.")
		print(f"Input items: {total}")
		print(f"Kept items: {len(enriched_kept_params)}")
		print(f"Dropped items (estimated): {max(0, total - len(enriched_kept_params))}")


class SysctlParamSelecter(BaseParamSelecter):
	# 初始化 sysctl 参数选择器。
	def __init__(self, model_name: str = "llama-3.3-70b"):
		super().__init__(model_name=model_name, prompt_file="select_prompt.txt", param_type="sysctl")


class BootParamSelecter(BaseParamSelecter):
	# 初始化 boot 参数选择器。
	def __init__(self, model_name: str = "llama-3.3-70b"):
		super().__init__(model_name=model_name, prompt_file="select_prompt.txt", param_type="boot")


class SysfsParamSelecter(BaseParamSelecter):
	# 初始化 sysfs 参数选择器。
	def __init__(self, model_name: str = "llama-3.3-70b"):
		super().__init__(model_name=model_name, prompt_file="select_prompt.txt", param_type="sysfs")


# 脚本直接执行时的入口提示。
if __name__ == "__main__":
	print("Selecter classes ready.")
