import json
import os
from typing import List, Dict, Any

# ================= 配置区域 =================
# 你的 JSON 文件路径
DATA_PATH = "/home/zjz/runtime_config/turningpool/target_machine/Boot_Parameters/boot_params_structured.json"
# 如果你还没有 OpenAI API Key，将此设为 True，脚本会使用模拟的 LLM 响应进行测试
USE_MOCK_LLM = False
API_KEY = "sk-ATv1IROcCtpKyOKXNYZi41gYEq8F3zjrEbr2bW6a3JZy4aj7"
BASE_URL = "https://aigc.x-see.cn/v1/"
MODEL_NAME = "gemini-3-pro-preview"
# ===========================================

# 模拟的 JSON 数据 (为了演示方便，如果找不到文件会使用这个)
MOCK_DATA = [
    {
        "name": "noaltinstr",
        "is_analyzable": True,
        "classification": {
            "subsystem": "Processor",
            "intent": "Feature_Control",
            "risk_level": "Moderate",
        },
        "tags": {
            "specific_tags": ["Patching"],
            "related_apps": ["Kernel"],
            "performance_impact": [],
        },
        "value_space": {"type": "Boolean", "options": ["0", "1"], "range": None},
    },
    {
        "name": "net.core.somaxconn",  # 假设这是被转换成 boot param 格式或者是 sysctl
        "is_analyzable": True,
        "classification": {
            "subsystem": "Network",
            "intent": "Performance_Tuning",
            "risk_level": "Safe",
        },
        "tags": {
            "specific_tags": ["TCP", "Connection"],
            "related_apps": ["Redis", "Nginx"],
            "performance_impact": ["Throughput"],
        },
        "value_space": {
            "type": "Continuous",
            "range": {"min": 128, "max": 65535},
            "options": None,
        },
    },
    {
        "name": "debug_locks",
        "is_analyzable": True,
        "classification": {
            "subsystem": "Debugging",
            "intent": "Debugging",
            "risk_level": "Safe",
        },
        "tags": {
            "specific_tags": ["Locking"],
            "related_apps": [],
            "performance_impact": [],
        },
        "value_space": {"type": "Boolean", "options": ["0", "1"], "range": None},
    },
    {
        "name": "intel_idle.max_cstate",
        "is_analyzable": True,
        "classification": {
            "subsystem": "Processor",
            "intent": "Performance_Tuning",
            "risk_level": "Moderate",
        },
        "tags": {
            "specific_tags": ["C-State", "Power"],
            "related_apps": ["Real-Time", "HFT"],
            "performance_impact": ["Latency"],
        },
        "value_space": {"type": "Enum", "options": [0, 1, 9], "range": None},
    },
]


class SmartParamSelector:
    def __init__(self, data_path):
        self.data = self._load_data(data_path)
        self.metadata = self._extract_metadata()
        if not USE_MOCK_LLM:
            from openai import OpenAI

            self.client = OpenAI(api_key=API_KEY, base_url=BASE_URL)

    def _load_data(self, path):
        if os.path.exists(path):
            with open(path, "r") as f:
                return json.load(f)
        else:
            print(f"[Warn] File {path} not found. Using MOCK data for demo.")
            return MOCK_DATA

    def _extract_metadata(self):
        """
        Scan the loaded data to extract available subsystems, intents, and tags.
        This helps in anchoring the LLM's response to actual existing values.
        """
        meta = {"subsystems": set(), "intents": set(), "tags": set()}
        for p in self.data:
            # We only care about analyzable parameters for the prompt context
            if not p.get("is_analyzable", False):
                continue

            # Extract Classification
            cls = p.get("classification", {})
            if cls.get("subsystem"):
                meta["subsystems"].add(cls["subsystem"])
            if cls.get("intent"):
                meta["intents"].add(cls["intent"])

            # Extract Tags
            tags = p.get("tags", {})
            for t in tags.get("specific_tags", []):
                meta["tags"].add(t)
            for t in tags.get("related_apps", []):
                meta["tags"].add(t)
            for t in tags.get("performance_impact", []):
                meta["tags"].add(t)

        return {k: sorted(list(v)) for k, v in meta.items()}

    def step1_analyze_intent(self, user_goal: str) -> Dict:
        """
        利用 LLM 将用户的自然语言目标转化为筛选标准
        """
        print(f"\n--- Step 1: LLM Analyzing User Intent: '{user_goal}' ---")

        # 准备 Prompt 上下文
        subsystems_ctx = ", ".join(self.metadata.get("subsystems", []))
        intents_ctx = ", ".join(self.metadata.get("intents", []))
        # Tags 可能会比较多，直接拼接
        tags_ctx = ", ".join(self.metadata.get("tags", []))

        if USE_MOCK_LLM:
            # 模拟 LLM 针对 "Redis 优化" 的返回
            print("[Mock] LLM generating criteria...")
            print(
                f"[Debug] Context injected - Subsystems: {len(self.metadata['subsystems'])}, Tags: {len(self.metadata['tags'])}"
            )
            return {
                "target_subsystems": ["Network", "Memory", "Processor"],
                "target_intents": ["Performance_Tuning"],
                "keywords": ["Throughput", "Latency", "Redis", "Database", "TCP"],
                "filter_risk": "Moderate",  # 允许的最大风险等级
            }

        prompt = f"""
        User Goal: "{user_goal}"
        
        System Metadata (Use these values to anchor your response):
        - Available Subsystems: [{subsystems_ctx}]
        - Available Intents: [{intents_ctx}]
        - Available Tags (Keywords/Apps/Impacts): [{tags_ctx}]

        Based on the user's goal, generate filtering criteria for Linux Kernel Parameters.
        Select 'target_subsystems' and 'target_intents' STRICTLY from the lists provided above.
        Select 'keywords' that are most relevant from the 'Available Tags' list, or strongly related synonyms.

        Output JSON format ONLY:
        {{
            "target_subsystems": [List of relevant subsystems],
            "target_intents": [List of relevant intents],
            "keywords": [List of 5-10 specific technical keywords matching the tags above],
            "filter_risk": "String (Safe, Moderate, or High - max acceptable risk)"
        }}
        """

        response = self.client.chat.completions.create(
            model=MODEL_NAME,
            messages=[{"role": "user", "content": prompt}],
            temperature=0,
            response_format={"type": "json_object"},
        )
        return json.loads(response.choices[0].message.content)

    def step2_hard_filter_and_score(self, criteria: Dict) -> List[Dict]:
        """
        使用 Python 硬规则进行清洗，并根据 LLM 的标准进行打分
        """
        print("\n--- Step 2: Applying Hard Rules & Scoring ---")
        candidates = []

        risk_map = {"Safe": 1, "Moderate": 2, "High": 3}
        max_risk = risk_map.get(criteria.get("filter_risk", "Safe"), 1)

        for param in self.data:
            name = param.get("name")

            # ================= 硬编码规则 (Hard-coded Rules) =================

            # 1. 有效性检查
            if not param.get("is_analyzable", False):
                continue

            # 2. 数据类型检查 (排除 String，保留 Boolean/Enum/Continuous)
            p_type = param["value_space"]["type"]
            if p_type == "String":
                continue  # 字符串空间太大，不适合自动调优

            # 3. 风险控制
            p_risk = param["classification"]["risk_level"]
            if risk_map.get(p_risk, 3) > max_risk:
                continue  # 风险太高，剔除

            # 4. Debug 参数通常不需要 (除非 LLM 明确要求 Debug)
            if (
                param["classification"]["subsystem"] == "Debugging"
                and "Debugging" not in criteria["target_subsystems"]
            ):
                continue

            # ================= 软评分逻辑 (Scoring) =================
            score = 0
            details = []

            # A. 子系统匹配 (+10分)
            if param["classification"]["subsystem"] in criteria["target_subsystems"]:
                score += 10
                details.append("Subsystem_Match")

            # B. 意图匹配 (+5分)
            if param["classification"]["intent"] in criteria["target_intents"]:
                score += 5
                details.append("Intent_Match")

            # C. 关键词命中 (+3分/个) - 这是最关键的语义关联
            # 检查 specific_tags, related_apps, performance_impact
            all_tags = (
                param["tags"].get("specific_tags", [])
                + param["tags"].get("related_apps", [])
                + param["tags"].get("performance_impact", [])
            )
            # 转小写比较
            criteria_keywords_lower = [k.lower() for k in criteria["keywords"]]
            hits = [
                tag
                for tag in all_tags
                if tag.lower() in criteria_keywords_lower
                or any(kw in tag.lower() for kw in criteria_keywords_lower)
            ]

            if hits:
                score += len(hits) * 3
                details.append(f"Keywords_Hit({len(hits)})")

            # 只有得分 > 0 才进入候选
            if score > 0:
                candidates.append(
                    {
                        "name": name,
                        "score": score,
                        "reason": ", ".join(details),
                        "full_data": param,
                    }
                )

        # 按分数降序排列
        candidates.sort(key=lambda x: x["score"], reverse=True)
        return candidates

    def run(self, user_goal, output_path="selected_params.json"):
        # 1. LLM 分析
        criteria = self.step1_analyze_intent(user_goal)
        """
        criteria = {
            "target_subsystems": ["Network", "Processor", "Kernel_Core"],
            "target_intents": ["Performance_Tuning"],
            "keywords": ["Throughput", "Latency", "TCP", "Socket", "Buffer"],
            "filter_risk": "Moderate"
        }
        """
        print(f"Criteria Generated: {json.dumps(criteria, indent=2)}")

        # 2. 筛选
        results = self.step2_hard_filter_and_score(criteria)

        # 3. 输出 Top 结果
        print(f"\n--- Final Results: Top {len(results)} Candidates ---")
        for idx, item in enumerate(results[:10]):  # 只显示前10个
            print(
                f"[{idx+1}] Score: {item['score']} | Name: {item['name'].ljust(30)} | Reasons: {item['reason']}"
            )

        # 4. 保存结果到文件
        final_list = [item["full_data"] for item in results]
        try:
            with open(output_path, "w") as f:
                json.dump(final_list, f, indent=2)
            print(
                f"\n[Info] Successfully saved {len(final_list)} candidates to '{output_path}'."
            )
        except Exception as e:
            print(f"\n[Error] Failed to save results: {e}")


if __name__ == "__main__":
    # 假设你的目标
    USER_TARGET = "I want to maximize throughput for apache server and improve performance of the benchmark of apache."

    selector = SmartParamSelector(DATA_PATH)
    selector.run(USER_TARGET)
