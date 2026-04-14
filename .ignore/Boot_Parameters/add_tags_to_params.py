import json
import re

input_file = "/home/zjz/runtime_config/knowledge_pool/Boot_Parameters/ubuntu_boot_params_parsed.json"
output_file = "/home/zjz/runtime_config/knowledge_pool/Boot_Parameters/ubuntu_boot_params_parsed_tagged.json"

def extract_tags_and_clean_desc(param):
    desc = param.get("description", "")
    # 匹配形如 [HW,ACPI] 或 [HW, ACPI] 的标签
    match = re.match(r"^\s*\[([^\]]+)\]\s*(.*)", desc)
    if match:
        tag_str = match.group(1)
        tags = [t.strip() for t in tag_str.split(",") if t.strip()]
        desc_clean = match.group(2).strip()
    else:
        tags = []
        desc_clean = desc.strip()
    param["tags"] = tags
    param["description"] = desc_clean
    return param

def main():
    with open(input_file, "r") as f:
        data = json.load(f)
    new_data = [extract_tags_and_clean_desc(p.copy()) for p in data]
    with open(output_file, "w") as f:
        json.dump(new_data, f, indent=4, ensure_ascii=False)
    print(f"已生成带tag的新文件: {output_file}")

if __name__ == "__main__":
    main()
