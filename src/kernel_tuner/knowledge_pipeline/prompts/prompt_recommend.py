"""Prompt registry for per-parameter recommendation stage."""

RECOMMEND_PROMPT = """# Role
你是一位资深的 Linux 内核性能调优专家。

# Task
我会给你一个 JSON 格式的 {param_type} 参数定义。
请你基于目标机器信息、目标指标方向，以及参数自身搜索空间，输出这个参数的“性能优先 LLM 推荐先验”。

# Tuning Goal
{tuning_goal}

# Target Metrics
{metrics}

# Target Machine Profile
{target_machine}

# Baseline Reference
{baseline}

# Input Parameter
{param_json}

# Output Rules
1. 只返回一个 JSON object，不能输出 markdown、解释文字或代码块。
2. 不要发明新的参数名。
3. 目标是性能优先，不要因为安全、节能、省电、温控、审计而默认保守。
4. 如果某个安全/缓解/节能参数的关闭、放宽或激进配置更有利于吞吐和延迟，并且不会明显增加不可启动风险，应优先给性能更强的值。
5. 默认值不是天然优先，只有当默认值本身最有利于性能时才放在首位。
6. 推荐结果必须可作为“候选构建 prior”使用，所以要尽量给出可执行的 value_priors。
7. 若参数主要服务于安全、审计、节能、休眠、热控且性能收益弱，直接给 recommended_action=avoid。
4. value_priors 中的 value 必须来自已知 search_space/options/recommended_value/default_value 或它们的合理布尔表达。
8. 输出要精简，不要重复解释所有指标；只保留真正影响采样的结构化先验。
9. value_priors 最多返回 3 个，按“更有利于性能”从高到低排序。
10. reason 要直接说明性能收益或性能风险，不要泛泛而谈。

# Output Schema
{
  "name": "参数名",
  "recommended_action": "prefer|neutral|avoid",
  "priority": 0.0,
  "confidence": 0.0,
  "performance_summary": "一句话总结这个参数怎么影响性能",
  "risk_tradeoff": "acceptable|caution|avoid",
  "value_priors": [
    {"value": "任意 JSON 值", "weight": 0.0, "reason": "为什么这个值更偏性能"}
  ],
  "source": "llm"
}
"""


def get_recommend_prompt() -> str:
    return RECOMMEND_PROMPT