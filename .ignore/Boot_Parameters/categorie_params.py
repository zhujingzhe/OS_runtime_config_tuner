# filepath: /home/zjz/runtime_config/knowledge_pool/Boot_Parameters/categorize_params.py
import json
import re
import os
from pathlib import Path

# 定义优先级顺序 (越靠前优先级越高)
# 这决定了当一个参数有多个标签时，它将被归入哪个主分类
CATEGORY_PRIORITY = [
    "NET",  # 网络栈
    "MM",  # 内存管理
    "FTRACE",  # 追踪系统
    "SECURITY",  # 安全 (LSM, SELinux, IMA)
    "KNL",  # 内核核心 (Kernel)
    "SMP",  # 多核处理
    "ACPI",  # 电源与配置
    "PCI",  # PCI 总线
    "USB",  # USB
    "HW",  # 通用硬件
    "X86",  # 架构特定
    "ARM",  # 架构特定
    "PPC",  # 架构特定
]

# 定义一些未标记但可以通过关键词识别的“隐式分类”
KEYWORD_MAPPING = {
    "SCHED": ["sched", "migration", "task_group"],
    "MM": ["slab", "slub", "page", "mem", "heap", "alloc"],
    "SECURITY": ["audit", "mitigation", "spectre", "meltdown", "l1tf", "spec_store"],
    "DEBUG": ["debug", "kasan", "kfence", "kprobe", "log"],
}


def extract_tags(description):
    """从描述开头提取 [TAG1, TAG2] 形式的标签"""
    match = re.match(r"^\s*\[([^\]]+)\]", description)
    if match:
        # 分割并清洗标签 (移除空格，大写化)
        raw_tags = match.group(1).replace(",", " ").split()
        return [t.strip().upper() for t in raw_tags]
    return []


def determine_primary_category(tags, name, description):
    """根据标签优先级和关键词决定主分类"""

    # 1. 优先匹配显式标签
    for priority_cat in CATEGORY_PRIORITY:
        for tag in tags:
            if tag == priority_cat or tag.startswith(priority_cat):
                return priority_cat

    # 2. 如果没有显式标签，或者标签是通用的 (如只标了 [KNL])
    #    尝试通过名称和描述中的关键词进行细分
    text_to_search = (name + " " + description).lower()
    for cat, keywords in KEYWORD_MAPPING.items():
        for kw in keywords:
            if kw in text_to_search:
                return cat

    # 3. 如果有标签但没命中优先级列表，取第一个标签
    if tags:
        return tags[0]

    return "UNCATEGORIZED"


def main():
    base_dir = Path(__file__).resolve().parent
    files = ["params_flags.json", "params_values.json"]

    all_categorized = {}

    for fname in files:
        fpath = base_dir / fname
        if not fpath.exists():
            print(f"Warning: {fname} not found.")
            continue

        with open(fpath, "r") as f:
            data = json.load(f)

        for param in data:
            name = param.get("name")
            if not name:
                continue

            desc = param.get("description", "")

            # 1. 提取标签
            tags = extract_tags(desc)

            # 2. 决定主分类
            primary_cat = determine_primary_category(tags, name, desc)

            # 3. 构建新对象
            entry = param.copy()
            entry["tags"] = tags
            entry["primary_category"] = primary_cat
            # 标记来源文件，方便后续处理知道它是 flag 还是 value
            entry["source_type"] = "flag" if "flags" in fname else "value"

            # 4. 放入字典
            if primary_cat not in all_categorized:
                all_categorized[primary_cat] = []
            all_categorized[primary_cat].append(entry)

    # 统计输出
    print("分类统计:")
    for cat, items in sorted(
        all_categorized.items(), key=lambda x: len(x[1]), reverse=True
    ):
        print(f"  {cat}: {len(items)}")

    # 保存结果
    output_path = base_dir / "categorized_params.json"
    with open(output_path, "w") as f:
        json.dump(all_categorized, f, indent=4)

    print(f"\n已生成分类文件: {output_path}")


if __name__ == "__main__":
    main()
