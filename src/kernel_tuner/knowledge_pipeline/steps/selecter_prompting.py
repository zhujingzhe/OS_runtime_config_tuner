import json
from typing import Any, Dict, List, Optional


def generate_select_prompt(
    param_type: str,
    tuning_goal: str,
    batch: List[Dict[str, Any]],
    prompt_template: str,
    tag_summary_text: Optional[str] = None,
    target_machine_text: Optional[str] = None,
) -> str:
    if not prompt_template:
        raise ValueError("Prompt template not loaded.")

    params_json_str = json.dumps(batch, indent=2, ensure_ascii=False)
    prompt = prompt_template
    prompt = prompt.replace("{param_type}", param_type)
    prompt = prompt.replace("{tuning_goal}", tuning_goal)
    prompt = prompt.replace("{params}", params_json_str)
    if tag_summary_text:
        prompt += (
            "\n\n# Runtime Tag Summary\n"
            "以下是本次输入参数在运行时统计得到的标签分布（用于辅助筛选，不可替代参数本身语义）：\n"
            f"{tag_summary_text}\n"
        )
    if target_machine_text:
        prompt += (
            "\n\n# Target Machine Profile\n"
            "以下是目标机器信息。请结合该信息做选择，并丢弃在该机器上明显不适用的参数（如架构/厂商不匹配项）：\n"
            f"{target_machine_text}\n"
        )
    if param_type == "sysctl":
        prompt += (
            "\n\n# Sysctl Necessity Gate (High Priority)\n"
            "你必须先判断参数是否值得改，再判断是否可调。以下情况默认丢弃：\n"
            "1) 默认值通常已足够，除非有明确瓶颈证据。\n"
            "2) 当前值/默认值已经非常大（近似无限上限），继续放大收益极低。\n"
            "3) 仅影响安全策略、调试行为、日志可观测性，而非吞吐/延迟关键路径。\n"
            "4) 仅在极端资源耗尽时才触发，且常规线上服务很少触达阈值。\n"
            "示例：fs.nr_open 通常不应纳入搜索空间。\n"
            "当你丢弃这类参数时，请在 dropped_reasons 中明确写出：\n"
            "‘必要性不足：默认值通常足够/接近无限上限/仅极端场景生效’。\n"
        )
    return prompt


def generate_search_space_prompt(
    item: Dict[str, Any],
    param_type: str,
    tuning_goal: str,
    tag_summary_text: Optional[str] = None,
    target_machine_text: Optional[str] = None,
) -> str:
    prompt = (
        "# Role\n"
        "你是一位资深的 Linux 内核性能调优专家，负责把已筛选参数转换为 Bayesian Optimization/TPE 可用搜索空间。\n\n"
        "# Tuning Goal\n"
        + (tuning_goal or "")
        + "\n\n"
        "# Input\n"
        f"param_type: {param_type}\n"
        "param_json:\n"
        + json.dumps(item, ensure_ascii=False, indent=2)
        + "\n\n"
        "# Output (STRICT JSON ONLY)\n"
        "只返回一个 JSON object，不能有 markdown/解释文字。结构如下：\n"
        "{\n"
        "  \"search_space\": {\n"
        "    \"variable_type\": one of [\"boolean\",\"integer\",\"enum\",\"string\"],\n"
        "    \"options\": array|null,\n"
        "    \"range\": {\"min\": number, \"max\": number, \"step\": number|null}|null,\n"
        "    \"distribution\": one of [\"uniform\",\"log_uniform\",\"power_of_two\",null],\n"
        "    \"default\": string|number|boolean|null,\n"
        "    \"options_exhaustive\": boolean,\n"
        "    \"needs_search_confirmation\": boolean,\n"
        "    \"search_confirmation_reason\": string|null,\n"
        "    \"notes\": string\n"
        "  }\n"
        "}\n\n"
        "- enum/boolean 必须给 options，且尽可能穷举所有可选值；若不能确认列全，options_exhaustive=false\n"
        "- integer 必须给 range（如果 safe_range 不明确，可给较保守范围）\n"
        "- 当你不能确认可选值是否列全，或不能确认 range 上下界/step 的可靠性时，needs_search_confirmation=true，并在 search_confirmation_reason 说明原因\n"
        "- 如果信息不足，使用保守范围并说明依据，不要返回空对象\n"
    )
    if tag_summary_text:
        prompt += (
            "\n# Runtime Tag Summary\n"
            "以下标签分布用于辅助判断搜索空间保守程度：\n"
            f"{tag_summary_text}\n"
        )
    if target_machine_text:
        prompt += (
            "\n# Target Machine Profile\n"
            "以下是目标机器信息，请生成可在该机器上落地的搜索空间：\n"
            f"{target_machine_text}\n"
        )
    return prompt
