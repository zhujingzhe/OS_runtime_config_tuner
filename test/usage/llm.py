import sys
import os
import json
from pathlib import Path
import time
import concurrent.futures

# -----------------------------------------------------------------------------
# 路径配置：将 src 目录加入 Python 搜索路径
# -----------------------------------------------------------------------------
current_file = Path(__file__).resolve()
project_root = current_file.parents[2]  # Adjust based on depth: test/usage/llm.py -> usage -> test -> root
src_path = project_root / "src"
sys.path.append(str(src_path))

try:
    from kernel_tuner.knowledge_pipeline.core.llm_client import LLMClient
except ImportError as e:
    print(f"Error importing LLMClient: {e}")
    print(f"sys.path: {sys.path}")
    sys.exit(1)

# -----------------------------------------------------------------------------
# 配置
# -----------------------------------------------------------------------------
# 模型名称 (需在 src/kernel_tuner/knowledge_pipeline/config/model_registry.yaml 中定义)
MODEL_NAME = "llama-3.3-70b"

# 输入数据文件
INPUT_FILE = project_root / "data/LLM_process_paramter/llama-3.3-70b/select/boot_optimization_space.json"
# INPUT_FILE = project_root / "data/knowledge_base/linux-6.8/boot_params/boot_params.json"

# 输出文件 (生成在当前脚本所在目录)
OUTPUT_FILE = current_file.parent / "boot_params_explanation_map.json"

# 测试处理数量 (设为 None 处理所有)
MAX_ITEMS = None

# 并发线程数
MAX_WORKERS = 50

def generate_explanation_prompt(param_info):
    """
    构建解释提示词
    """
    return f"""
Please explain the following Linux kernel boot parameter in simple, concise Chinese (Run 0).

**Parameter Name**: {param_info.get('name')}
**Original Description**: {param_info.get('description')}

**要求**:
说明这个参数是否对应于kconfig（编译参数）中的某个选项，如果是（就是说它们对应的功能是同一模块的），请指出对应的选项名称和位置（如有在开头说yes，如果没有说no）。
然后再说说它有什么用

Example Output:
{{
    "explanation": "yes，此参数对应于 kconfig 中的 CONFIG_XXX 选项，通常用于..."
}}
"""

def process_single_param(client, param, idx, total_count):
    """
    处理单个参数的函数，用于并发执行
    """
    name = param.get("name", "Unknown")
    
    # 构建 Prompt
    prompt = generate_explanation_prompt(param)
    messages = [
        {"role": "system", "content": "You are a Linux Kernel expert helper."},
        {"role": "user", "content": prompt}
    ]

    result_entry = {
        "name": name,
        "original_desc": param.get("description"),
        "explanation_zh": ""
    }

    try:
        # 调用模型 (OpenAI Client 是线程安全的)
        response_text = client.chat(messages, temperature=0.3)
        
        # 简单的后处理试图提取 JSON
        explanation = response_text
        import re
        json_match = re.search(r"\{.*\}", response_text, re.DOTALL)
        if json_match:
            try:
                loaded = json.loads(json_match.group(0))
                explanation = loaded.get("explanation", response_text)
            except:
                pass
        
        result_entry["explanation_zh"] = explanation
        # 简单的单行日志输出
        # print(f"Finished: {name}") 
        return result_entry

    except Exception as e:
        print(f"Error processing {name}: {e}")
        result_entry["error"] = str(e)
        result_entry["explanation_zh"] = str(e)
        return result_entry

def main():
    if not INPUT_FILE.exists():
        print(f"Error: Input file not found at {INPUT_FILE}")
        return

    print(f"Loading data from {INPUT_FILE}...")
    with open(INPUT_FILE, "r", encoding="utf-8") as f:
        data = json.load(f)

    # 兼容列表或 {'params': []} 格式
    params_list = data if isinstance(data, list) else data.get("params", [])
    
    # 截取测试数量
    target_params = params_list[:MAX_ITEMS] if MAX_ITEMS else params_list
    total_count = len(target_params)
    
    print(f"Processing {total_count} parameters using model '{MODEL_NAME}'...")
    print(f"Concurrency Level: {MAX_WORKERS} threads")

    # 初始化客户端
    client = LLMClient(model_name=MODEL_NAME)
    
    results = []

    # 使用线程池并发执行
    print("Starting thread pool...")
    start_time = time.time()
    
    with concurrent.futures.ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:
        # 提交所有任务
        futures = {executor.submit(process_single_param, client, param, idx, total_count): idx for idx, param in enumerate(target_params)}
        
        # 使用 as_completed 获取结果
        completed_count = 0
        for future in concurrent.futures.as_completed(futures):
            completed_count += 1
            idx = futures[future]
            try:
                result = future.result()
                results.append(result)
                
                # 每完成 10 个打印一次进度
                if completed_count % 10 == 0 or completed_count == total_count:
                    elapsed = time.time() - start_time
                    print(f"Progress: {completed_count}/{total_count} ({elapsed:.1f}s) - Last finished: {result.get('name')}")
                    
            except Exception as exc:
                print(f"Task {idx} generated an exception: {exc}")

    # 简单排序
    results.sort(key=lambda x: x.get("name", ""))

    # 保存结果
    print(f"Saving {len(results)} results to {OUTPUT_FILE}...")
    with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
        json.dump(results, f, indent=4, ensure_ascii=False)
    
    print("Done.")

if __name__ == "__main__":
    main()
