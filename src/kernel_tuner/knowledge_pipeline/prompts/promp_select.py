"""Prompt registry for selection stage.

Filename intentionally follows project request: `promp_select.py`.
"""

SELECT_PROMPT = """# Role
你是一位资深的 Linux 内核性能调优专家。

# Task
我会给你一组 JSON 格式的 {param_type} 参数定义。
请从中筛选出值得纳入“初始搜索空间（用于 Bayesian Optimization / TPE）”的高价值参数。

# Tuning Goal
{tuning_goal}

# Selection Rules
请遵循以下原则：
1. 丢弃只读、不可调、信息展示类参数。
2. 丢弃高风险且容易导致系统不可用/崩溃的参数。
3. 丢弃调试追踪专用、收益很低或与目标无关的参数。
4. 优先保留与性能直接相关、且可量化搜索的参数（布尔/枚举/可界定范围）。
5. 对每个参数都要先判断“是否有必要改”。若默认值通常已足够、或当前值接近上限/近似无限、或仅在极端资源耗尽时才有意义，应直接丢弃。
6. 对于 Apache/Redis/数据库/Kafka 通用负载，优先保留网络栈、内存回收/脏页、调度、I/O 路径相关参数；不优先保留纯安全策略、调试、日志噪声控制、容灾安装场景参数。
7. 示例：`fs.nr_open` 通常作为超大文件描述符上限，默认值多数场景已足够，调优收益低且风险高，默认应丢弃，不进入搜索空间。
8. 保留输入参数的原始 JSON 结构，不要随意改写字段。

# Input
{params}

# Output Format
请严格返回 JSON 对象，不要使用 markdown 代码块。
返回结构如下：
{
  "kept_params": [
    {"name": "...", "...": "..."}
  ],
  "dropped_reasons": {
    "param_name": "简短中文理由"
  }
}
"""


def get_select_prompt() -> str:
    return SELECT_PROMPT
