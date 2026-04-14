import json
import os
import sys
from pathlib import Path
import openai
from tqdm import tqdm
from concurrent.futures import ThreadPoolExecutor, as_completed

# === 1. Configuration & Paths ===
API_KEY = "sk-ATv1IROcCtpKyOKXNYZi41gYEq8F3zjrEbr2bW6a3JZy4aj7"
BASE_URL = "https://aigc.x-see.cn/v1/"
MODEL_NAME = "gemini-1.5-pro-preview"
MAX_WORKERS = 16
MAX_RETRIES = 3  # Add retry configuration

client = openai.OpenAI(api_key=API_KEY, base_url=BASE_URL)

CURRENT_DIR = Path(__file__).parent
INPUT_FILE = CURRENT_DIR / "sysctl_params_writable.json"
OUTPUT_FILE = CURRENT_DIR / "sysctl_params_structured.json"

# === 2. Prompt Template ===
PROMPT_TEMPLATE = """# Role Definition
You are a Linux Kernel Performance Tuning Expert.
Your task is to analyze 'sysctl' parameters (runtime kernel tunables) and structure them into a strict JSON format for an automated Bayesian Optimization system.

# Target Hardware Context (CRITICAL)
- **Machine Type**: Personal Laptop (Not a high-end Server).
- **Constraints**:
    - **Memory**: Limited (Assume 16GB-32GB total). Do NOT allow changes that reserve GBs of memory (e.g., hugepages) unless extremely conservative.
    - **Network**: Wi-Fi/Ethernet for client/dev use. Do NOT disabling IPv4/IPv6 stacks completely.
    - **Safety**: System stability is PARAMOUNT. The machine must remain bootable and connected via SSH/WiFi.

# Input Data
- Parameter Name: {name}
- Current Value: {value}
- Inferred Type: {type_inferred}

# Processing Instructions

## 1. Classification (Fixed Taxonomy)
Analyze the function of the parameter based on its hierarchy (e.g., net.ipv4.*, vm.*, kernel.*).
- **Subsystem**: Choose ONE from:
    - `Networking`: (net.*) TCP/IP stacks, queuing disciplines, flow control.
    - `Virtual_Memory`: (vm.*) Swapping, dirty pages, caching, compaction.
    - `Kernel_Core`: (kernel.*) Scheduling, PID management, RCU, locking.
    - `Filesystem`: (fs.*) VFS caches, file handles, quotas, inotify.
    - `Device_Drivers`: (dev.*) Cdrom, raid, scsi, tty.
    - `User_ABI`: (abi.*) Application binary interface settings.
    - `Security`: (kernel.yml*, net.ipv4.conf.* rp_filter, etc.) Hardening settings.
- **Intent**: Choose ONE from [Performance_Tuning, Debugging, Stability_Fix, Security_Hardening, Feature_Control].
- **Risk_Level**: Choose ONE from:
    - `Safe`: Low risk, easily reversible (e.g., tcp_timestamps).
    - `Moderate`: May impact throughput/latency significantly (e.g., dirty_ratio).
    - `High`: Can cause OOM, network disconnection, or panic (e.g., panic_on_oom, shmmax).

## 2. Contextual Tagging (Free Taxonomy)
- **Specific_Tags**: Extract 3-5 technical keywords (e.g., "TCP_Congestion", "HugePages", "Swappiness", "Inotify", "NUMA").
- **Related_Apps**: Infer which workloads care most. (e.g., `net.ipv4.tcp_tw_reuse` -> ["Nginx", "Haproxy", "Web_Server"]).
- **Performance_Impact**: If Intent is 'Performance_Tuning', specify metrics: [Throughput, Latency, Jitter, Power, Boot_Time]. Else [].

## 3. Value Space Analysis (CRITICAL SAFETY RULES)
Define the search space for optimization.
- **Type**: Determine the data type.
    - `Boolean`: 0 or 1.
    - `Enum`: Discrete integer/string choices (e.g., 0, 1, 2 for log levels).
    - `Continuous`: Integer/Float range (e.g., memory bytes, time in ms).
    - `String`: Complex/Text values (e.g., congestion control algorithm names).
    - `Multi_Int`: List of integers (e.g., "min default max" for tcp buffers).

- **Options**:
    - If `Boolean` or `Enum`: List valid values.
    - If `String`: List known valid algorithms or strings (e.g., ["cubic", "reno", "bbr"]).

- **Range & Distribution**: If `Continuous`:
    - **Min/Max**: Infer SAFE bounds from the metric.
        - **SAFETY**: For memory-related thresholds (bytes/pages), MAX must NOT exceed 1GB (1073741824 bytes) unless totally sure.
        - **SAFETY**: For network backlog/queues, MAX should be conservative (e.g., <= 10000) to avoid buffer bloat on a laptop.
        - **SAFETY**: Any threshold (gc_thresh) MUST require min >= 128 (NEVER 0). 0 can break networking.
        - If 'Current Value' is large (e.g., 262144), Max might be 4x or 10x that.
        - If 'Current Value' is percentage (e.g., 60), Max is 100.
    - **Step**: Suggest meaningful step.
        - Memory/Bytes: 1024 or 4096 (Power_of_2 distribution often implies step=0).
    - **Distribution**:
        - `Uniform`: Linear scale.
        - `Log_Uniform`: Orders of magnitude (e.g., 100 to 10M).
        - `Power_of_2`: STRICT $2^k$ constraint.

- **Values_Structure** (For `Multi_Int` only):
    - Describe what each integer represents (e.g., ["min", "default", "max"]).

- **Syntax_Hint**:
    - Required for `String` or `Multi_Int`. (e.g., "space-separated integers", "algorithm name").

# Output Constraints
1. Output **ONLY** valid JSON.
2. If unknown/unsafe to tune, set "is_analyzable": false.
3. If parameters are dangerous for a laptop (e.g., hugepages allocation, disabling basic networking), mark as "is_analyzable": false OR set Risk_Level to "High".

# Output JSON Schema
{{
  "name": "{name}",
  "current_value": "{value}",
  "is_analyzable": true,
  "classification": {{
    "subsystem": "String",
    "intent": "String",
    "risk_level": "String"
  }},
  "tags": {{
    "specific_tags": ["String"],
    "related_apps": ["String"],
    "performance_impact": ["String"]
  }},
  "value_space": {{
    "type": "Boolean | Enum | Continuous | String | Multi_Int",
    "options": [number or string],     
    "range": {{"min": number, "max": number, "step": number}},
    "distribution": "Uniform | Log_Uniform | Power_of_2",
    "structure": ["description_of_int1", "description_of_int2"],
    "syntax_hint": "String"
  }}
}}
"""


import time  # Need time for sleep
import random  # Add jitter if needed


def analyze_param(param, index):
    prompt = PROMPT_TEMPLATE.format(
        name=param["name"],
        value=param["value"],
        type_inferred=param.get("type_inferred", "unknown"),
    )

    for attempt in range(MAX_RETRIES):
        try:
            response = client.chat.completions.create(
                model=MODEL_NAME,
                messages=[{"role": "user", "content": prompt}],
                temperature=0,
                response_format={"type": "json_object"},
            )
            content = response.choices[0].message.content

            if not content:
                raise ValueError("Empty response content")

            usage = response.usage
            return index, json.loads(content), usage

        except Exception as e:
            # Only print error on the last attempt or if it's a critical error
            is_last_attempt = attempt == MAX_RETRIES - 1

            if is_last_attempt:
                print(f"Error analyzing {param['name']} (Final Attempt): {e}")
                error_res = {
                    "name": param["name"],
                    "is_analyzable": False,
                    "error": str(e),
                }
                return index, error_res, None
            else:
                # Wait before retry (exponential backoff: 1s, 2s, 4s...)
                sleep_time = (2**attempt) + random.uniform(0, 1)
                time.sleep(sleep_time)

    # Should not be reached due to return in loop, but for safety:
    return (
        index,
        {
            "name": param["name"],
            "is_analyzable": False,
            "error": "Max retries exceeded",
        },
        None,
    )


def main():
    if not INPUT_FILE.exists():
        print(f"Input file not found: {INPUT_FILE}")
        return

    with open(INPUT_FILE, "r", encoding="utf-8") as f:
        all_params = json.load(f)

    # Filter out empty or obviously non-tunable entries if necessary
    # sysctl_params_writable.json might be large, you can slice it for testing
    # all_params = all_params[:20]

    print(
        f"Starting analysis of {len(all_params)} sysctl parameters with {MAX_WORKERS} threads..."
    )

    results_map = {}
    total_tokens = {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}

    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:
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

    sorted_results = [
        results_map[i] for i in range(len(all_params)) if i in results_map
    ]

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
