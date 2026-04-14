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
# The structured "washed" data containing tags and classifications
SOURCE_DATA_FILE = Path(
    "/home/zjz/runtime_config/turningpool/target_machine/Boot_Parameters/boot_params_structured.json"
)
OUTPUT_FILE = CURRENT_DIR / "boot_params_chosen.json"

# Target Scenario
TUNING_GOAL = "I want to maximize throughput and reduce latency for a high-performance server (e.g., Apache/Nginx/Database). Focus on CPU scheduling, Memory management, Network stack, and Hardware performance."

# === Hardcoded Filters ===
# 1. Exclusions
HARDCODED_EXCLUDE_KEYWORDS = [
    "debug",
    "kasan",
    "lockup",
    "test",
    "trace",
    "ftrace",
    "kgdb",
    "bttv",
    "drm",
    "video",
]

# 1.1 Known Risky/Critical Parameters
CRASH_RISK_BLACKLIST = [
    "init",
    "root",
    "ro",
    "rw",
    "console",
    "resume",
    "noinitrd",
    "initrd",
]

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
    }

    for i, param in enumerate(data):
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

        # Handle specific_tags (can be list or dict? Check data structure)
        # In boot_params_structured.json it seems to be in tags["specific_tags"] (list)
        t_list = tags.get("specific_tags", [])
        if isinstance(t_list, list):
            for t in t_list:
                stats["specific_tags"][t] += 1

    return stats


def get_llm_selection(stats, goal):
    """
    Asks LLM to select relevant tags based on the tuning goal.
    """

    # Prepare Prompt
    # We send the available categories to the LLM
    subsystems_str = ", ".join([f"{k}" for k, _ in stats["subsystems"].most_common(50)])
    intents_str = ", ".join([f"{k}" for k, _ in stats["intents"].most_common(20)])
    # We don't send all specific tags, maybe just top 100
    tags_str = ", ".join([f"{k}" for k, _ in stats["specific_tags"].most_common(100)])

    prompt = f"""
I am tuning Linux Kernel Boot Parameters.
My Goal: "{goal}"

I have a dataset of kernel parameters categorized by Subsystem, Intent, and Tags.
Please select the most relevant categories that I should focus on to achieve my goal.

Available Subsystems: {subsystems_str}
Available Intents: {intents_str}
Common Tags: {tags_str}

Please return a JSON object with the following fields:
1. "selected_subsystems": A list of subsystems relevant to performance (e.g., Memory, Scheduler, Network).
2. "selected_intents": A list of intents (e.g., Performance, Trade-off).
3. "relevant_keywords": A list of free-form keywords to search for in parameter names or tags (e.g., "hugepage", "isolation", "pci").

Format:
{{
  "selected_subsystems": ["..."],
  "selected_intents": ["..."],
  "relevant_keywords": ["..."]
}}
"""

    print(">>> Sending request to LLM...")
    try:
        response = client.chat.completions.create(
            model=MODEL_NAME,
            messages=[
                {
                    "role": "system",
                    "content": "You are a Linux Kernel expert specializing in performance tuning.",
                },
                {"role": "user", "content": prompt},
            ],
            temperature=0.2,
        )
        content = response.choices[0].message.content
        # Extract JSON from code block if present
        if "```json" in content:
            content = content.split("```json")[1].split("```")[0].strip()
        elif "```" in content:
            content = content.split("```")[1].split("```")[0].strip()

        selection = json.loads(content)
        return selection
    except Exception as e:
        print(f"LLM Error: {e}")
        # Fallback
        return {
            "selected_subsystems": ["Memory", "Scheduler"],
            "selected_intents": ["Performance_Tuning"],
            "relevant_keywords": ["huge", "isol", "rcu", "numa"],
        }


def filter_data(data, selection):
    """
    Filters the dataset based on LLM selection.
    """
    print(f"\nApplying Filters: {selection}")

    kept_params = []

    target_subsystems = set(s.lower() for s in selection.get("selected_subsystems", []))
    target_intents = set(s.lower() for s in selection.get("selected_intents", []))
    keywords = [k.lower() for k in selection.get("relevant_keywords", [])]

    for param in data:
        name = param.get("name", "").lower()

        # 1. Hard Exclusion
        if any(bad in name for bad in HARDCODED_EXCLUDE_KEYWORDS):
            continue
        if any(bad == name.strip("=") for bad in CRASH_RISK_BLACKLIST):
            continue

        # 2. Check Criteria
        cls = param.get("classification", {})
        param_sub = cls.get("subsystem", "").lower()
        param_intent = cls.get("intent", "").lower()

        # Logic:
        # Keep if (Subsystem MATCHES) OR (Intent MATCHES) OR (Keyword in Name/Tags)

        is_match = False

        # Subsystem Match
        if param_sub in target_subsystems:
            is_match = True

        # Intent Match
        if param_intent in target_intents:
            is_match = True

        # Keyword Match
        # Check name and specific tags
        tags = param.get("tags", {}).get("specific_tags", [])
        combined_text = (name + " " + " ".join(tags)).lower()

        for k in keywords:
            if k in combined_text:
                is_match = True
                break

        if is_match:
            kept_params.append(param)

    return kept_params


def main():
    print(f"Loading data from {SOURCE_DATA_FILE}...")
    data = load_data(SOURCE_DATA_FILE)
    print(f"Total params loaded: {len(data)}")

    # 1. Statistics
    stats = collect_tags_statistics(data)

    # 2. LLM Selection
    selection = get_llm_selection(stats, TUNING_GOAL)
    print("LLM Selection:", json.dumps(selection, indent=2))

    # 3. Filter
    filtered_data = filter_data(data, selection)

    # 4. Save
    print(f"Selected {len(filtered_data)} parameters.")
    with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
        json.dump(filtered_data, f, indent=2, ensure_ascii=False)
    print(f"Saved to {OUTPUT_FILE}")


if __name__ == "__main__":
    main()
