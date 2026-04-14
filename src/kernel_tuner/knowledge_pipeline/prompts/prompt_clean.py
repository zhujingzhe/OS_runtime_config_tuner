"""Prompt registry for parameter tagging and filtering stage.

This module is the FIRST stage of the pipeline: Triage and Filtering.
It only identifies, categorizes, and tags parameters so useless ones
(desktop, legacy, debug) can be hard-coded out before building the search space.
"""

# -----------------------------------------------------------------------------
# 公共规则与标签定义 (专为粗筛过滤设计)
# -----------------------------------------------------------------------------
COMMON_REQUIREMENTS = """
硬性要求 (必须严格遵守):
- 输出【必须】是一个单一的、合法的JSON对象（绝对不要输出 Markdown 代码块，不要注释）。
- 顶层键（Top-level keys）必须是输入数据中确切的参数名称或路径。
- 你的唯一目标是给这些参数“打标”，判断它们是否对服务器高性能/高吞吐量调优有潜在价值。

固定分类集 (必须选择其一):
[CPU, Memory, Network, Disk/IO, Security, Debugging, Power, Virtualization, Other]

过滤专用元数据 (必须严格判断，用于后续代码的硬编码粗筛):
1) category (字符串, 必填): 从上述固定分类集中选择其一。
2) arch_dependency (字符串, 必填): 适用的CPU架构。选 ["independent", "x86", "arm", "loongarch", "powerpc", "riscv", "other"] (无明显依赖选 independent)。
3) is_debug_tool (布尔值, 必填): true 表示专门用于调试、追踪或故障注入（如 ftrace, slub_debug）；正常运行参数选 false。
4) is_log_control (布尔值, 必填): true 表示仅控制日志级别、打印输出或屏蔽警告；选 false 表示会影响实际运行状态。
5) hardware_exclusive (字符串 或 null, 必填): 特定厂商硬件（如 "Intel CPU", "Mellanox NIC"）填描述；通用子系统（如 TCP, 标准PCI）填 null。
6) is_desktop_media_cruft (布尔值, 必填): true 表示严格用于桌面、音视频、蓝牙、摇杆等非服务器核心设备；服务器环境选 false。
7) workload_bias (字符串, 必填): 描述主要优化倾向，选 ["throughput" (吞吐量), "latency" (低延迟), "power_efficiency" (省电), "realtime" (硬实时), "neutral" (中立)]。
8) is_legacy_or_compat (布尔值, 必填): true 表示为兼容旧架构/废弃接口保留的参数；现代系统选 false。
9) is_container_safe (布尔值 或 null, 必填): true 表示可在容器(Docker/K8s)内安全修改不影响宿主机；false 表示全局参数；无法判断或不适用填 null。

语义标签 (用于后续归类):
10) tags (字符串数组, 必填): 优先从该池选择：[sched, rcu, idle, huge, slub, slab, page, numa, pci, iommu, net, tcp, audit, mitigation, watchdog, nmi, cgroup, psi, isolation, nohz]。若含黑名单词汇(debug_layer, bttv, joy, mouse, snd, drm等)，必须加入 "blacklist_hit" 标签。
11) notes (字符串 或 null, 必填): 存放简短的判断理由或歧义说明。
"""

# -----------------------------------------------------------------------------
# 各个场景专用的 Prompt 模板 (只做打标)
# -----------------------------------------------------------------------------
BOOT_TEMPLATE = """你是一个 Linux 内核专家。你的任务是为自动化调优系统执行【第一阶段：参数粗筛与打标】。

任务:
给定一个包含 Linux 内核启动参数 (Boot Parameters) 的 JSON 列表，为每个参数生成严格的过滤标签 JSON。
你不需要解析如何配置它，只需要评估它"是什么"以及"适不适合用于服务器性能调优"。

输入数据:
{params}

{common_requirements}

请输出合法的JSON格式结果，确保包含上述1到11的字段。
"""

SYSCTL_TEMPLATE = """你是一个 Linux 性能调优工程师。你的任务是为自动化调优系统执行【第一阶段：运行时参数粗筛与打标】。

任务:
给定一个包含 Linux sysctl 变量的 JSON 列表，为每个变量生成严格的过滤标签 JSON。
你不需要提供具体的值范围或推荐值，只需要评估它"是什么"以及"是否对高吞吐量服务器调优有价值"。

输入数据:
{params}

{common_requirements}

对于 is_container_safe 字段，请特别注意评估该 sysctl 是否具有 namespace 隔离属性（如 net.ipv4.* 通常是 true，而 vm.* 通常是 false）。

请输出合法的JSON格式结果，确保包含上述1到11的字段。
"""

SYSFS_TEMPLATE = """你是一个 Linux 硬件与系统调优专家。你的任务是为自动化调优系统执行【第一阶段：sysfs 节点粗筛与打标】。

任务:
给定一个包含 sysfs 路径的 JSON 列表，为每个路径生成严格的过滤标签 JSON。
你不需要提供写入语法，只需要评估该接口"控制什么"以及"是否应该暴露给性能调优算法"。

输入数据:
{params}

{common_requirements}

注意处理包含 `{index}` 占位符的路径模板。请输出合法的JSON格式结果，确保包含上述1到11的字段。
"""


# -----------------------------------------------------------------------------
# 动态组装提示词字典
# -----------------------------------------------------------------------------
FILTERING_PROMPTS = {
    "boot": BOOT_TEMPLATE.replace("{common_requirements}", COMMON_REQUIREMENTS),
    "sysctl": SYSCTL_TEMPLATE.replace("{common_requirements}", COMMON_REQUIREMENTS),
    "sysfs": SYSFS_TEMPLATE.replace("{common_requirements}", COMMON_REQUIREMENTS),
}


def get_filtering_prompt(prompt_type: str) -> str:
    key = (prompt_type or "").strip().lower()
    if key not in FILTERING_PROMPTS:
        raise KeyError(f"Unknown filtering prompt type: {prompt_type}")
    return FILTERING_PROMPTS[key]


def get_clean_prompt(prompt_type: str) -> str:
    """Backward-compatible alias for older cleaner loader."""
    return get_filtering_prompt(prompt_type)
