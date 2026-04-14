import json
import os
import sys
from pathlib import Path
from collections import Counter
import openai

# === Configuration ===
API_KEY = "sk-ATv1IROcCtpKyOKXNYZi41gYEq8F3zjrEbr2bW6a3JZy4aj7"
BASE_URL = "https://aigc.x-see.cn/v1/"
MODEL_NAME = "gpt-4o-mini"

# Paths
CURRENT_DIR = Path(__file__).parent
# Assuming the previous step's output is here
SOURCE_DATA_FILE = Path(
    "/home/zjz/runtime_config/turningpool/target_machine/sysctl_parameters/sysctl_params_structured.json"
)
OUTPUT_FILE = CURRENT_DIR / "sysctl_params_chosen.json"

# Target Scenario (You can modify this)
TUNING_GOAL = "I want to maximize throughput for apache server and improve performance of the benchmark of apache."

# === Hardcoded Filters (Matrix B) ===
# 1. Exclusions: Parameters containing these strings in name or tags will be REMOVED (Priority High)
HARDCODED_EXCLUDE_KEYWORDS = ["ipv6", "appletalk", "ax25", "rose", "x25"]

# 1.1 Known Crash/Risky Parameters (Blacklist)
# Based on previous crash logs (e.g., Network Crash / OOM)
CRASH_RISK_BLACKLIST = [
    "vm.nr_hugepages",  # High Risk: Can consume all RAM immediately (OOM)
    "vm.nr_overcommit_hugepages",  # High Risk: OOM
    "kernel.pid_max",  # High Risk: Can prevent new process creation if too low
    "net.core.netdev_unregister_timeout_secs",  # High Risk: Can hang network stack
]

# 2. Inclusions: Force include specific categories (Union with LLM selection)
HARDCODED_INCLUDE_CRITERIA = {
    "selected_subsystems": [],  # e.g. ["Networking"]
    "selected_intents": [],
    "relevant_specific_tags": [],
}

client = openai.OpenAI(api_key=API_KEY, base_url=BASE_URL)


def load_data(filepath):
    if not filepath.exists():
        print(f"Error: Source file not found at {filepath}")
        sys.exit(1)
    with open(filepath, "r", encoding="utf-8") as f:
        return json.load(f)


def collect_tags_statistics(data):
    """
    Collects unique values and counts for all classification fields and tags.
    """
    stats = {
        "subsystems": Counter(),
        "intents": Counter(),
        "risk_levels": Counter(),
        "specific_tags": Counter(),
        "related_apps": Counter(),
    }

    for i, param in enumerate(data):
        # Safety check for data integrity
        if not isinstance(param, dict):
            print(f"[Warning] Skipping malformed item at index {i}: Type {type(param)}")
            continue

        # Skip if not analyzable or valid
        if not param.get("is_analyzable", False):
            continue

        cls = param.get("classification", {})
        tags = param.get("tags", {})

        if cls.get("subsystem"):
            stats["subsystems"][cls["subsystem"]] += 1
        if cls.get("intent"):
            stats["intents"][cls["intent"]] += 1
        if cls.get("risk_level"):
            stats["risk_levels"][cls["risk_level"]] += 1

        for tag in tags.get("specific_tags", []):
            stats["specific_tags"][tag] += 1
        for app in tags.get("related_apps", []):
            stats["related_apps"][app] += 1

    return stats


def get_llm_selection(stats, goal):
    """
    Asks LLM to select relevant tags based on the tuning goal.
    """

    # Prepare lists for Prompt
    subsystems_list = list(stats["subsystems"].keys())
    intents_list = list(stats["intents"].keys())
    risks_list = list(stats["risk_levels"].keys())
    # Take top 50 tags to avoid context overflow if too many
    specific_tags_list = [t[0] for t in stats["specific_tags"].most_common(50)]

    prompt = f"""
# Context
I have a large dataset of Linux Kernel Sysctl parameters. 
I want to filter these parameters to create a smaller, focused search space for a specific tuning goal.

# Tuning Goal
"{goal}"

# Available Classifications (from dataset)
- Subsystems: {json.dumps(subsystems_list)}
- Intents: {json.dumps(intents_list)}
- Risk Levels: {json.dumps(risks_list)}
- Top Specific Tags: {json.dumps(specific_tags_list)}

# Task
Select the most relevant categories that align with the Tuning Goal.
1. **Subsystems**: Select relevant subsystems (e.g., if tuning network, exclude 'fs' or 'vm' unless relevant).
2. **Intents**: Generally select 'Performance_Tuning' or 'Feature_Control'. Avoid 'Debugging' unless goal is troubleshooting.
3. **Risk_Levels**: Select acceptable risk levels. usually 'Safe' and 'Moderate'. Avoid 'High' unless necessary.
4. **Key_Specific_Tags**: Select specific tags that are highly relevant (e.g. "TCP", "Congestion").

# Output Format
Return a strict JSON object:
{{
    "selected_subsystems": ["Subsystem1", ...],
    "selected_intents": ["Intent1", ...],
    "selected_risk_levels": ["Safe", ...],
    "relevant_specific_tags": ["Tag1", ...]
}}
"""

    print("Asking LLM to select filters...")
    try:
        response = client.chat.completions.create(
            model=MODEL_NAME,
            messages=[{"role": "user", "content": prompt}],
            temperature=0.1,
            response_format={"type": "json_object"},
        )
        content = response.choices[0].message.content
        print("\n[LOG] LLM Raw Response:")
        print(content)
        return json.loads(content)
    except Exception as e:
        print(f"LLM Error: {e}")
        sys.exit(1)


def filter_parameters(data, criteria):
    """
    Filters the data based on LLM Selection UNION Hardcoded Inclusion,
    MINUS Hardcoded Exclusion.
    """
    # 1. Merge Criteria (Matrix A U B)
    selected_subs = set(criteria.get("selected_subsystems", [])) | set(
        HARDCODED_INCLUDE_CRITERIA.get("selected_subsystems", [])
    )
    selected_intents = set(criteria.get("selected_intents", [])) | set(
        HARDCODED_INCLUDE_CRITERIA.get("selected_intents", [])
    )
    selected_risks = set(criteria.get("selected_risk_levels", []))
    # Hardcoded risk inclusion not typically needed, but can be added if required.

    # Not strictly using specific tags for inclusive filtering unless we change logic to OR.
    # Current logic relies on strict Subsystem criteria.

    filtered = []

    for param in data:
        if not isinstance(param, dict):
            continue

        if not param.get("is_analyzable", False):
            continue

        name = param.get("name", "")
        tags_obj = param.get("tags", {})
        specific_tags = tags_obj.get("specific_tags", [])

        # === 2. Check Exclusions (Priority 1) ===
        # Exclude EXACT matches from Crash Blacklist
        if name in CRASH_RISK_BLACKLIST:
            continue

        # Exclude if name or any tag matches the keyword
        is_excluded = False
        for ex in HARDCODED_EXCLUDE_KEYWORDS:
            if ex in name or ex in specific_tags:
                is_excluded = True
                break
        if is_excluded:
            continue

        cls = param.get("classification", {})

        # === 3. Check Classification (Intersection of Subsystem/Intent/Risk) ===
        # Note: If HARDCODED_INCLUDE added a subsystem, it is now in selected_subs

        # Check Subsystem
        if cls.get("subsystem") not in selected_subs:
            continue

        # Check Intent
        if cls.get("intent") not in selected_intents:
            continue

        # Check Risk
        if cls.get("risk_level") not in selected_risks:
            continue

        filtered.append(param)

    return filtered


def main():
    print(f"Loading data from {SOURCE_DATA_FILE}...")
    data = load_data(SOURCE_DATA_FILE)
    print(f"Total parameters loaded: {len(data)}")

    # 1. Collect Stats
    stats = collect_tags_statistics(data)
    print(
        f"Found {len(stats['subsystems'])} subsystems, {len(stats['intents'])} intents."
    )

    # 2. Get LLM Selection
    print(f"Target Tuning Goal: {TUNING_GOAL}")
    selection = get_llm_selection(stats, TUNING_GOAL)

    print("\n=== LLM Selection Criteria ===")
    print(json.dumps(selection, indent=2))

    # 3. Filter
    filtered_data = filter_parameters(data, selection)
    print(
        f"\nFiltering complete. Reduced from {len(data)} to {len(filtered_data)} parameters."
    )

    # 4. Save
    if not OUTPUT_FILE.parent.exists():
        OUTPUT_FILE.parent.mkdir(parents=True, exist_ok=True)

    with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
        json.dump(filtered_data, f, indent=2, ensure_ascii=False)

    print(f"Filtered parameters saved to: {OUTPUT_FILE}")


if __name__ == "__main__":
    main()
