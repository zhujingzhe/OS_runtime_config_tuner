import json
import re

# 输入文件（您刚才scp过来的文件）
INPUT_FILE = "knowledge_pool/Boot_Parameters/ubuntu_boot_params_parsed.json"
OUTPUT_FILE = "tuning_candidates.json"

# 1. 定义过滤器
# 排除列表：如果包含这些标签或关键词，直接扔掉
BLACKLIST_TAGS = [
    "OSS",
    "ALSA",
    "MOUSE",
    "KEYBOARD",
    "FB",
    "DRM",
    "M68k",
    "S390",
    "SPARC",
    "PPC",
]
BLACKLIST_KEYWORDS = ["debug", "verbose", "print", "test", "fail", "dump"]
# 注意：虽然关掉debug能提升性能，但盲目调整debug参数风险大，建议后续手动添加 specific 的

# 关注列表：必须包含这些关键词才会被选入“高性能候选池”
INTEREST_KEYWORDS = [
    "sched",  # 调度器
    "numa",  # 内存架构
    "page",  # 内存分页
    "huge",  # 大页内存
    "slub",  # 内存分配器
    "rcu",  # 锁机制
    "isolation",  # 核心隔离
    "idle",  # 空闲状态
    "tick",  # 时钟中断
    "pstate",  # CPU频率控制
    "cstate",  # 节能状态
    "cache",  # 缓存
    "prefetch",  # 预取
    "swiotlb",  # IO相关
    "iommu",  # 硬件直通
]


def analyze_params():
    with open(INPUT_FILE, "r", encoding="utf-8") as f:
        raw_data = json.load(f)

    candidates = []

    print(f"原始参数数量: {len(raw_data)}")

    for item in raw_data:
        name = item.get("name", "").lower()
        desc = item.get("description", "").lower()

        # 1. 安全过滤 (排除显而易见的无关硬件)
        if any(bad in desc for bad in BLACKLIST_TAGS):
            continue

        # 2. 核心筛选 (命中关键词)
        # 我们寻找名字里或描述里包含性能关键词的参数
        score = 0
        matched_keywords = []
        for kw in INTEREST_KEYWORDS:
            if kw in name or kw in desc:
                score += 1
                matched_keywords.append(kw)

        # 只有命中至少一个关键词才保留
        if score > 0:
            # 尝试推断参数类型 (这很难精确，只能启发式)
            param_type = "unknown"
            if "=" not in item.get("full_text", ""):
                param_type = "boolean (flag)"
            elif "format:" in desc or "range" in desc:
                param_type = "integer/range"
            elif "enabled" in desc or "disabled" in desc:
                param_type = "boolean (switch)"

            candidates.append(
                {
                    "name": item["name"],
                    "keywords": matched_keywords,
                    "inferred_type": param_type,
                    "description_snippet": item["description"][:100]
                    + "...",  # 只存前100字方便预览
                }
            )

    print(f"筛选后的候选参数数量: {len(candidates)}")

    # 按关键词相关性排序
    candidates.sort(key=lambda x: len(x["keywords"]), reverse=True)

    with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
        json.dump(candidates, f, indent=2)

    print(f"候选列表已保存至: {OUTPUT_FILE}")
    print("请打开此文件，人工挑选最终要测试的参数。")


if __name__ == "__main__":
    analyze_params()
