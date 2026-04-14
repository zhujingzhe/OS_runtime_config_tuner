import json
import os
import time
import random
from pathlib import Path
import openai
from tqdm import tqdm
from concurrent.futures import ThreadPoolExecutor, as_completed

# === 1. 配置与路径 ===
API_KEY = "sk-ATv1IROcCtpKyOKXNYZi41gYEq8F3zjrEbr2bW6a3JZy4aj7"
BASE_URL = "https://aigc.x-see.cn/v1/"
MODEL_NAME = "gemini-3-pro-preview"
MAX_WORKERS = 8  # 批量处理时建议减小并发数，避免 Trigger 频率限制
BATCH_SIZE = 5  # 每组询问 5 个参数
MAX_RETRIES = 3

client = openai.OpenAI(api_key=API_KEY, base_url=BASE_URL)

CURRENT_DIR = Path(__file__).parent
INPUT_FILE = CURRENT_DIR / "sysctl_params_writable.json"
OUTPUT_FILE = CURRENT_DIR / "sysctl_params_explanations.json"

# === 2. Prompt 搭建 ===
PROMPT_TEMPLATE = """# Role
你是一位资深的 Linux 内核工程师和系统性能调优专家。

# Task
我会给你一组 `sysctl` 内核参数名称及其当前值。请为每一个参数提供专业、准确且易懂的中文解释。

# Requirements
1. **含义解释**：说明该参数控制内核的哪个具体功能。
2. **性能影响**：简述调优该参数可能带来的性能提升或稳定性风险。
3. **输出格式**：必须严格输出为 JSON 格式，键（Key）为参数名，值（Value）为对应的中文解释字符串。

# Input Data
{params_list}

# Output Example
{{
  "net.ipv4.tcp_rmem": "控制 TCP 接收缓冲区的内存限制。包含三个值：最小值、默认值和最大值。调大此值可提升高带宽长延迟网络下的吞吐量，但会增加内存消耗。",
  ...
}}
"""


def analyze_batch(params_batch):
    # 构建输入列表的文本描述
    params_text = "\n".join(
        [f"- {p['name']} (当前值: {p['value']})" for p in params_batch]
    )
    prompt = PROMPT_TEMPLATE.format(params_list=params_text)

    for attempt in range(MAX_RETRIES):
        try:
            response = client.chat.completions.create(
                model=MODEL_NAME,
                messages=[{"role": "user", "content": prompt}],
                temperature=0.3,
                response_format={"type": "json_object"},
            )
            content = response.choices[0].message.content
            if not content:
                raise ValueError("Empty response")

            batch_result = json.loads(content)
            usage = response.usage
            return batch_result, usage

        except Exception as e:
            if attempt == MAX_RETRIES - 1:
                print(f"Error processing batch: {e}")
                # 失败时返回空的解释以便后续合并
                return {p["name"]: "解析失败" for p in params_batch}, None
            time.sleep((2**attempt) + random.uniform(0, 1))


def main():
    if not INPUT_FILE.exists():
        print(f"Input file not found: {INPUT_FILE}")
        return

    with open(INPUT_FILE, "r", encoding="utf-8") as f:
        all_params = json.load(f)

    # 将参数切分为每 5 个一组
    batches = [
        all_params[i : i + BATCH_SIZE] for i in range(0, len(all_params), BATCH_SIZE)
    ]

    print(f"开始解析 {len(all_params)} 个参数，分为 {len(batches)} 组处理...")

    final_explanations = {}
    total_tokens = 0

    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:
        future_to_batch = {
            executor.submit(analyze_batch, batch): batch for batch in batches
        }

        for future in tqdm(as_completed(future_to_batch), total=len(batches)):
            batch_res, usage = future.result()
            if batch_res:
                final_explanations.update(batch_res)
            if usage:
                total_tokens += usage.total_tokens

    # 保存结果
    with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
        json.dump(final_explanations, f, indent=2, ensure_ascii=False)

    print(f"\n解析完成！结果已保存至: {OUTPUT_FILE}")
    print(f"总消耗 Token: {total_tokens}")


if __name__ == "__main__":
    main()
