import json
import os
import time
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor, as_completed
from tqdm import tqdm
import openai

# === 1. 配置参数 ===
API_KEY = "sk-ATv1IROcCtpKyOKXNYZi41gYEq8F3zjrEbr2bW6a3JZy4aj7"
BASE_URL = "https://aigc.x-see.cn/v1/"
MODEL_NAME = "gemini-3-pro-preview"
MAX_WORKERS = 8  # 并发数
BATCH_SIZE = 5  # 每批处理5个参数
MAX_RETRIES = 3

# === 2. 路径设置 ===
CURRENT_DIR = Path(__file__).parent
# 输入文件：上一轮粗筛后的文件
INPUT_FILE = CURRENT_DIR / "boot_params_chosen.json"
# 输出文件：最终清洗后、带有搜索空间的参数，用于 TPE/贝叶斯优化
OUTPUT_FILE = CURRENT_DIR / "boot_optimization_space.json"

client = openai.OpenAI(api_key=API_KEY, base_url=BASE_URL)

# === 3. 提示词 (PROMPT) ===
SYSTEM_PROMPT = """
# Role
您是一位资深的 Linux 内核启动参数（Boot Parameters）调优专家。

# Task
我会给您一组 JSON 格式的启动参数定义。请作为一个把关者，从这些已经部分清洗过的参数中，**筛选**出真正值得投入资源进行**自动化调优（Bayesian Optimization / TPE）**的高价值参数。

# Input Format
输入的每个参数结构如下（已包含预解析的 value_space）：
```json
{
  "name": "accept_memory=",
  "classification": { ... },
  "value_space": {
      "type": "Enum",
      "options": ["eager", "lazy"], 
      "range": null
  },
  ...
}
```

# Filtering Criteria (筛选标准)
## ❌剔除（EXCLUDE）：
1. **纯硬件/驱动Workaround**：如 `pci=nobios`, `i8042.nopnp`，除非它是用于性能通用的。
2. **极高风险/导致无法启动**：
    - 哪怕分类是 Performance，如果错误设置会导致 kernel panic 或无法挂载 rootfs (e.g. `root=`, `init=`, `console=`, `earlyprintk`).
    - `mem=` (除非为了模拟低内存环境，否则生产环境不建议随意限制物理内存).
    - `maxcpus=` (同上，除非为了隔离).
3. **调试/追踪专用**：`debug`, `kasan`, `kmemleak`, `ftrace`, `log_buf_len` (除非是为了减少 overhead 必须关闭它们).
4. **值空间不明确或不可搜**：
    - `value_space` 为 null 或 type="String" 且含有自由文本。
    - 选项过多且无序 (e.g. 复杂的 bitmap 如果没有明确说明位定义).

## ✅保留（KEEP）：
1. **核心性能子系统**：
    - **Scheduler**: `skew_tick`, `nohz`, `nohz_full`, `isolcpus`.
    - **Memory**: `hugepages`, `transparent_hugepage`, `slub_debug`, `cma`, `numa_balancing`.
    - **Mitigations**: `mitigations=`, `pti=`, `spectre_v2=` (关闭它们通常能提升性能，值得尝试).
    - **Process/RCU**: `rcu_nocbs`, `rcu_nocb_poll`.
    - **IOMMU/PCI**: `intel_iommu`, `iommu`.
2. **明确的搜索空间**：
    - Boolean/Flag (`on`/`off`, `0`/`1`).
    - Enum (`always`/`never`/`madvise`).
    - Integer Range (`1` to `N`).

# Output Requirement
请返回一个 JSON 对象，包含两个字段：
1. `kept_params`: 列表，保留下来的参数对象（**保持原始输入的完整 JSON 结构**，不要修改内容，除非你需要修正错误的 value_space，但尽量保持原样）。
2. `dropped_reasons`: 字典，Key 是被丢弃的参数名，Value 是丢弃的简短中文理由（方便后续复盘）。

**请直接返回 JSON 数据，不要包含 markdown 代码块标记。**
"""


def process_batch(batch_data):
    # 将 batch 数据转换为文本
    params_text = json.dumps(batch_data, indent=2)

    user_prompt = f"""
请分析以下 {len(batch_data)} 个启动参数，按要求进行筛选：

{params_text}
"""

    for attempt in range(MAX_RETRIES):
        try:
            response = client.chat.completions.create(
                model=MODEL_NAME,
                messages=[
                    {"role": "system", "content": SYSTEM_PROMPT},
                    {"role": "user", "content": user_prompt},
                ],
                temperature=0.1,  # 降低随机性
                response_format={"type": "json_object"},
            )

            content = response.choices[0].message.content

            # 清洗 markdown 标记
            content = content.replace("```json", "").replace("```", "").strip()

            try:
                result = json.loads(content)
                return result
            except json.JSONDecodeError:
                print(f"JSON 解析失败: {content[:50]}...")
                continue

        except Exception as e:
            if attempt == MAX_RETRIES - 1:
                print(f"Batch 处理失败: {e}")
                return None
            time.sleep(1)

    return None


def main():
    if not INPUT_FILE.exists():
        print(f"未找到输入文件: {INPUT_FILE}")
        return

    # 1. 读取上一轮粗筛的结果
    print(f"读取输入文件: {INPUT_FILE}")
    with open(INPUT_FILE, "r", encoding="utf-8") as f:
        raw_data = json.load(f)

    if not isinstance(raw_data, list):
        print("错误：输入文件必须是 JSON 列表格式")
        return

    print(f"总计待精筛参数: {len(raw_data)} 个")

    # 2. 分批处理
    batches = [
        raw_data[i : i + BATCH_SIZE] for i in range(0, len(raw_data), BATCH_SIZE)
    ]

    final_kept_params = []
    all_dropped_reasons = {}

    print(f"开始 LLM 精筛，共 {len(batches)} 个批次，并发数: {MAX_WORKERS}...")

    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:
        futures = {executor.submit(process_batch, batch): batch for batch in batches}

        for future in tqdm(
            as_completed(futures), total=len(batches), desc="Processing"
        ):
            result = future.result()
            if result:
                if "kept_params" in result and isinstance(result["kept_params"], list):
                    final_kept_params.extend(result["kept_params"])
                if "dropped_reasons" in result and isinstance(
                    result["dropped_reasons"], dict
                ):
                    all_dropped_reasons.update(result["dropped_reasons"])

    # 3. 输出结果
    print("\n=== 筛选完成 ===")
    print(f"输入数量: {len(raw_data)}")
    print(f"保留数量: {len(final_kept_params)}")
    print(f"丢弃数量: {len(raw_data) - len(final_kept_params)}")

    # 写入最终参数空间文件
    with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
        json.dump(final_kept_params, f, indent=2, ensure_ascii=False)

    # 写入丢弃日志
    log_file = CURRENT_DIR / "boot_params_dropped_log.json"
    with open(log_file, "w", encoding="utf-8") as f:
        json.dump(all_dropped_reasons, f, indent=2, ensure_ascii=False)

    print(f"优化空间已保存至: {OUTPUT_FILE}")
    print(f"丢弃日志已保存至: {log_file}")


if __name__ == "__main__":
    main()
