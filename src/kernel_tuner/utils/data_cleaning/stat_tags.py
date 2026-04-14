import json
from collections import Counter

input_file = (
    "/home/zjz/runtime_config/knowledge_pool/reference_docs/kernel_parameters_raw.json"
)


def main():
    with open(input_file, "r") as f:
        data = json.load(f)
    tag_counter = Counter()
    for item in data:
        tags = item.get("tags", [])
        tag_counter.update(tags)
    print("所有出现过的tag及其出现次数：")
    for tag, count in tag_counter.most_common():
        print(f"{tag}")
    print(f"\n总tag种类数: {len(tag_counter)}")


if __name__ == "__main__":
    main()
