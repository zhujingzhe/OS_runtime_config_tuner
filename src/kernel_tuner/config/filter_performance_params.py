import json
import re
from pathlib import Path

project_root = Path(__file__).resolve().parents[2]
input_path = project_root / "knowledge_pool" / "Boot_Parameters" / "param_space.json"
output_path = project_root / "remote_tuning" / "config" / "search_space.json"

# 定义性能相关的关键词
# 只有包含这些关键词的参数才会被纳入搜索空间
PERFORMANCE_KEYWORDS = [
    "sched",  # 调度器
    "rcu",  # Read-Copy-Update 机制
    "idle",  # CPU 空闲状态
    "huge",  # 大页内存
    "slub",  # 内存分配器
    "slab",
    "page",  # 内存页管理
    "numa",  # 非一致性内存访问
    "pci",  # PCI 总线
    "iommu",  # I/O 内存管理单元
    "net",  # 网络
    "tcp",
    "audit",  # 审计 (通常关闭以提升性能)
    "mitigation",  # 漏洞缓解 (通常关闭以提升性能)
    "watchdog",  # 不仅用于调试，有时也会影响性能
    "nmi",
    "cgroup",
    "psi",  # Pressure Stall Information
    "isolation",
    "nohz",  # 动态时钟
]

# 定义明确不需要的关键词 (黑名单)
BLACKLIST_KEYWORDS = [
    "debug_layer",  # 纯调试输出
    "bttv",  # 电视卡驱动
    "joy",  # 手柄
    "mouse",
    "keyboard",
    "sound",
    "snd",
    "drm",
    "backlight",
    "acpi_osi",  # 操作系统接口字符串，主要用于兼容性
]


def is_relevant(name, desc):
    full_text = (name + " " + desc).lower()

    # 1. 检查黑名单
    for kw in BLACKLIST_KEYWORDS:
        if kw in name.lower():  # 名字中包含黑名单词汇直接排除
            return False

    # 2. 检查白名单
    for kw in PERFORMANCE_KEYWORDS:
        if kw in full_text:
            return True

    return False


def generate_search_config(param_info):
    """
    根据参数元数据生成 Optuna 搜索空间定义
    """
    p_type = param_info.get("type")

    config = {}

    # 1. Flag 类型 (开/关)
    if p_type == "flag":
        config = {"type": "categorical", "choices": ["on", "off"]}

    # 2. Boolean 类型
    elif p_type == "boolean":
        config = {
            "type": "categorical",
            "choices": [
                "0",
                "1",
            ],  # 或者 "on", "off", "y", "n" 取决于内核偏好，大部分接受 0/1
        }

    # 3. Enum 类型
    elif p_type == "enum":
        # 如果选项太多（>10），可能不太好搜，这里先直接用
        config = {"type": "categorical", "choices": param_info["values"]}

    # 4. Integer 类型
    elif p_type == "integer":
        # 对于没有范围的整数，我们很难自动生成搜索空间。
        # 策略：即使是整数，我们也尝试把它当作 categorical，提供几个常见值试试？
        # 或者直接跳过，因为 risk 太大。
        # 这里为了演示，如果是某些特定名字，我们给它硬编码范围，否则跳过。
        if "cstate" in param_info.get("full_text", ""):
            config = {"type": "int", "min": 0, "max": 9}
        else:
            return None  # 无法确定范围的整数，跳过

    # 5. String 类型
    else:
        # 字符串也是无法自动搜索的，除非我们有预定义的列表
        return None

    return config


def main():
    if not input_path.exists():
        print(f"Error: {input_path} not found. Run extract_param_space.py first.")
        return

    with open(input_path, "r") as f:
        full_space = json.load(f)

    refined_space = {}

    print(f"Total params available: {len(full_space)}")

    for name, info in full_space.items():
        description = info.get("description", "")

        if is_relevant(name, description):
            search_config = generate_search_config(info)
            if search_config:
                refined_space[name] = search_config

    # 硬编码补充几个非常关键但可能解析失败的参数
    if "mitigations" not in refined_space:
        refined_space["mitigations"] = {
            "type": "categorical",
            "choices": ["off", "auto"],
        }

    if "audit" not in refined_space:
        refined_space["audit"] = {"type": "categorical", "choices": ["0", "1"]}

    print(f"Selected relevant params: {len(refined_space)}")

    with open(output_path, "w") as f:
        json.dump(refined_space, f, indent=4)

    print(f"Refined search space saved to {output_path}")


if __name__ == "__main__":
    main()
