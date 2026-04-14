import json
import os
import sys
from pathlib import Path
import openai
from tqdm import tqdm
from concurrent.futures import ThreadPoolExecutor, as_completed

# === 1. 配置与路径 ===
# 尝试复用现有的 API 配置
API_KEY = "sk-ATv1IROcCtpKyOKXNYZi41gYEq8F3zjrEbr2bW6a3JZy4aj7"
BASE_URL = "https://aigc.x-see.cn/v1/"
MODEL_NAME = "gpt-4o-mini"
MAX_WORKERS = 16  # 并发线程数

client = openai.OpenAI(api_key=API_KEY, base_url=BASE_URL)

CURRENT_DIR = Path(__file__).parent
INPUT_FILE = CURRENT_DIR / "boot_params.json"
OUTPUT_FILE = CURRENT_DIR / "boot_params_structured.json"

# === 2. Prompt 模板 ===
PROMPT_TEMPLATE = """# Role Definition
You are a Linux Kernel Performance Tuning Expert and Data Architect.
Your task is to analyze raw Linux Kernel Boot Parameters and structure them into a strict JSON format for an automated Bayesian Optimization system.

# Input Data
- Parameter Name: {name}
- Raw Description: {description}

# Processing Instructions

## 1. Classification (Fixed Taxonomy)
Analyze the function of the parameter and assign strictly defined tags.
- **Subsystem**: Choose ONE from [Kernel_Core, Memory, Network, Storage_FS, Processor, Hardware_Drivers, Security, Debugging, Virtualization, Power_Mgmt].
- **Intent**: Choose ONE from [Performance_Tuning, Debugging, Stability_Fix, Feature_Control, Security_Hardening, Hardware_Enablement].
- **Risk_Level**: Choose ONE from:
    - `Safe`: Low risk (e.g., logging verbosity).
    - `Moderate`: May impact performance or minor functionality.
    - `High`: Can cause boot failure, filesystem corruption, or hardware damage.

## 2. Contextual Tagging (Free Taxonomy)
- **Specific_Tags**: Extract 3-5 technical keywords (e.g., "NUMA", "RCU", "NVMe", "Intel_VT-d").
- **Related_Apps**: Infer which applications/workloads care about this parameter most. (e.g., for `net.core.somaxconn` -> ["Redis", "Nginx", "High_Concurrency_Server"]).
- **Performance_Impact**: If Intent is 'Performance_Tuning', specify the target metrics: [Throughput, Latency, Jitter, Power, Boot_Time]. If not applicable, use [].

## 3. Value Space Analysis (CRITICAL)
Define the search space for the optimization algorithm.
- **Type**: Determine the data type.
    - `Flag`: **NEW**. A pure toggle switch. The parameter takes NO value. Presence = Enabled, Absence = Disabled/Default. (e.g., `quiet`, `ro`, `debug`).
    - `Boolean`: Requires an explicit value assignment. (e.g., `audit=1`, `selinux=0`).
    - `Enum`: Discrete choices (integers or strings) where intermediate values are invalid.
    - `Continuous`: Numerical range (e.g., buffer size, timeout) where values can be interpolated.
    - `String`: Complex formats (e.g., cpulist, key=value pairs, device paths, hex addresses).
- **Options**:
    - If Type is `Boolean` or `Enum`, list ALL valid values.
    - If Type is `String` and there are common/predefined values, list them here as examples.
- **Range & Distribution**: If Type is `Continuous`:
    - **Min/Max**: Define strict or safe bounds.
    - **Step**: Suggest a meaningful search stride. (e.g., 4096 for page alignment). If Distribution is 'Power_of_2', set step to 0 or null.
    - **Distribution**: **NEW**. Choose the search strategy:
        - `Uniform`: Standard linear spacing (default).
        - `Log_Uniform`: Good for wide ranges (e.g., 100 .. 10M).
        - `Power_of_2`: STRICT constraint where values MUST be $2^k$ (e.g., 2, 4, 8, 16...).
- **Syntax_Hint**: **NEW**. Critical for `String` or `Continuous` types.
    - For `String`: **REQUIRED**. Define the valid parameter space. Describe the allowed format, regex pattern, or structural constraints. (e.g., "format: <ip>:<port>", "regex: [0-9a-fA-F]+", "cpulist: 0-{{N-1}}").
    - For `Continuous`: Clarify units if ambiguous (e.g., "bytes", "seconds").
    - Leave null/empty for Flag/Boolean.

# Output Constraints
1. Output **ONLY** valid JSON.
2. If the description is empty or too vague to analyze, set "is_analyzable": false.

# Output JSON Schema
{{
  "name": "{name}",
  "is_analyzable": true,
  "classification": {{
    "subsystem": "String",
    "intent": "String",
    "risk_level": "String"
  }},
  "tags": {{
    "specific_tags": ["String", "String"],
    "related_apps": ["String"],
    "performance_impact": ["String"]
  }},
  "value_space": {{
    "type": "Flag | Boolean | Enum | Continuous | String",
    "options": [number or string],     
    "range": {{"min": number, "max": number, "step": number}},
    "distribution": "Uniform | Log_Uniform | Power_of_2",
    "syntax_hint": "String",
    "default_value": "String"
  }}
}}
"""


def analyze_param(param, index):
    """
    分析单个参数
    :param param: 参数字典
    :param index: 原始列表中的索引，用于结果排序
    :return: (index, structured_data, usage)
    """
    prompt = PROMPT_TEMPLATE.format(
        name=param["name"], description=param["description"]
    )

    try:
        response = client.chat.completions.create(
            model=MODEL_NAME,
            messages=[{"role": "user", "content": prompt}],
            temperature=0,
            response_format={"type": "json_object"},  # 强制 JSON 输出
        )
        content = response.choices[0].message.content
        usage = response.usage
        return index, json.loads(content), usage
    except Exception as e:
        print(f"Error analyzing {param['name']}: {e}")
        # 返回错误结果，保持索引
        error_res = {
            "name": param["name"],
            "is_analyzable": False,
            "error": "LLM analysis failed",
        }
        return index, error_res, None


def main():
    if not INPUT_FILE.exists():
        print(f"Input file not found: {INPUT_FILE}")
        return

    with open(INPUT_FILE, "r", encoding="utf-8") as f:
        all_params = json.load(f)

    print(
        f"Starting analysis of {len(all_params)} parameters with {MAX_WORKERS} threads..."
    )

    # 用于暂存无序的结果：{index: result}
    # 这样最后可以根据 index 重新排序，恢复原始顺序
    results_map = {}

    total_tokens = {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}

    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:
        # 提交所有任务，携带索引
        # future_to_param = {executor.submit(analyze_param, param, i): param for i, param in enumerate(all_params)}

        # 使用 list 存储 futures 以便 tqdm 追踪
        futures = [
            executor.submit(analyze_param, param, i)
            for i, param in enumerate(all_params)
        ]

        for future in tqdm(as_completed(futures), total=len(futures)):
            index, structured_data, usage = future.result()

            results_map[index] = structured_data

            if usage:
                total_tokens["prompt_tokens"] += usage.prompt_tokens
                total_tokens["completion_tokens"] += usage.completion_tokens
                total_tokens["total_tokens"] += usage.total_tokens

    # 重组结果：按 index 0..N 排序
    sorted_results = [
        results_map[i] for i in range(len(all_params)) if i in results_map
    ]

    # 保存最终结果
    with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
        json.dump(sorted_results, f, indent=2, ensure_ascii=False)

    print("\n" + "=" * 30)
    print("Analysis Completed!")
    print(f"Results saved to: {OUTPUT_FILE}")
    print(f"Total Prompt Tokens: {total_tokens['prompt_tokens']}")
    print(f"Total Completion Tokens: {total_tokens['completion_tokens']}")
    print(f"Total Total Tokens: {total_tokens['total_tokens']}")
    print("=" * 30)


if __name__ == "__main__":
    main()
