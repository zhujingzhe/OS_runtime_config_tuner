import json
import os
import openai
import time

# LLM 配置
API_KEY = "sk-ATv1IROcCtpKyOKXNYZi41gYEq8F3zjrEbr2bW6a3JZy4aj7"
BASE_URL = "https://aigc.x-see.cn/v1/"
MODEL_NAME = "gpt-4o"  # 使用高级模型进行清洗，如果想省钱可以用 gpt-3.5-turbo


class LLMCleaner:
    def __init__(self, api_key, base_url, model_name):
        self.api_key = api_key
        self.base_url = base_url
        self.model_name = model_name

        openai.api_key = self.api_key
        openai.base_url = self.base_url

    def clean_batch(self, params_batch):
        prompt = self._generate_prompt(params_batch)

        try:
            response = openai.chat.completions.create(
                model=self.model_name,
                messages=[
                    {
                        "role": "system",
                        "content": "You are a Linux Kernel expert and a data engineer. Your task is to analyze Linux kernel boot parameters and structure them into a machine-readable JSON format.",
                    },
                    {"role": "user", "content": prompt},
                ],
                temperature=0.1,  # 低温度以保证输出结构稳定
            )
            content = response.choices[0].message.content
            usage = response.usage

            # 清理可能的 Markdown 代码块标记
            content = content.replace("```json", "").replace("```", "").strip()

            # 尝试修复常见的 JSON 错误（如尾部逗号）
            parsed_json = None
            try:
                parsed_json = json.loads(content)
            except json.JSONDecodeError:
                # 尝试移除最后一个非括号字符前的逗号
                fixed_content = content.strip()
                if fixed_content.endswith("}"):
                    last_comma_index = fixed_content.rfind(",")
                    last_brace_index = fixed_content.rfind("}")
                    if (
                        last_comma_index != -1
                        and last_brace_index != -1
                        and last_comma_index < last_brace_index
                    ):
                        import re

                        fixed_content = re.sub(r",\s*}", "}", fixed_content)
                        fixed_content = re.sub(r",\s*]", "]", fixed_content)
                        parsed_json = json.loads(fixed_content)

                if parsed_json is None:
                    raise

            return parsed_json, usage

        except Exception as e:
            print(f"Error cleaning batch: {e}")
            return None, None

    def _generate_prompt(self, params_batch):
        params_json_str = json.dumps(params_batch, indent=2)
        return f"""
Please analyze the provided JSON list of Linux boot parameters. For each parameter, extract structured metadata carefully.

**CRITICAL RULE: DO NOT confuse the parameter's OWN values with its side effects or equivalencies.**
Many descriptions say "Equivalent to: param1=off, param2=0". In such cases, `param1` and `param2` are NOT values for the current parameter. Only extract values that can actually follow the `{params_batch[0]['name'] if params_batch else 'parameter'}`.

**1. Classification Standards:**
*   **`bool`**: Simple flag (e.g. `quiet`) or 0/1, on/off.
*   **`int`**: Numeric value. Suggest a safe `min`/`max` range based on kernel knowledge if not explicit.
*   **`categorical`**: A fixed set of string options (e.g. `off`, `auto`, `auto,nosmt`).
*   **`string`**: Complex formats, paths, or arbitrary strings.

**2. Category Selection:**
Pick one: `Scheduler`, `Memory`, `Network`, `Security`, `Hardware`, `Power`, `Debugging`, `Virtualization`, `Filesystem`, `Other`.

**3. Extraction Protocol:**
*   **Choices (for categorical)**: ONLY extract values that set the parameter itself. 
    *   *Example Error*: For `mitigations=`, do NOT include `nopti` or `nospectre_v2` in choices; those are what `mitigations=off` *does* internally. The only choices for `mitigations` are `off`, `auto`, and `auto,nosmt`.
*   **Ranges (for int)**: Always provide a `min` and `max`. If the max is unknown, suggest a reasonable maximum for a modern system (e.g. 1024 for small counts, 1048576 for buffers).

**4. Output Format:**
Return a JSON object where keys are parameter names:
{{
  "parameter_name": {{
    "type": "int | bool | categorical | string",
    "category": "...",
    "description_summary": "Clean, short summary",
    "min": number_or_null,
    "max": number_or_null,
    "choices": ["val1", "val2"] 
  }}
}}

**Input Data:**
{params_json_str}
"""


def main():
    input_file_path = "/home/zjz/runtime_config/knowledge_pool/Boot_Parameters/ubuntu_boot_params_parsed.json"
    output_file_path = "/home/zjz/runtime_config/knowledge_pool/Boot_Parameters/cleaned_boot_params_top100_v2.json"

    # 读取原始数据
    with open(input_file_path, "r") as f:
        data = json.load(f)

    # 取前100个进行正式清洗
    batch_size = 20
    target_count = 100
    cleaned_data = {}

    cleaner = LLMCleaner(API_KEY, BASE_URL, MODEL_NAME)

    print(f"Starting to clean top {target_count} parameters with IMPROVED prompt...")

    total_tokens = 0
    prompt_tokens = 0
    completion_tokens = 0

    for i in range(0, target_count, batch_size):
        batch = data[i : i + batch_size]
        print(f"Processing batch {i} to {i + batch_size}...")

        result, usage = cleaner.clean_batch(batch)
        if result:
            cleaned_data.update(result)
            print(f"Batch {i} processed successfully.")
            if usage:
                prompt_tokens += usage.prompt_tokens
                completion_tokens += usage.completion_tokens
                total_tokens += usage.total_tokens
                print(
                    f"  Usage: P={usage.prompt_tokens}, C={usage.completion_tokens}, T={usage.total_tokens}"
                )
        else:
            print(f"Batch {i} failed.")

        time.sleep(1)

    # 保存结果
    with open(output_file_path, "w") as f:
        json.dump(cleaned_data, f, indent=4)

    print(f"\nCleaning complete. Saved to {output_file_path}")
    print(f"Total Token Usage: {total_tokens}")


if __name__ == "__main__":
    main()
