import json
import os


def convert_json_to_readable(json_file, output_format="markdown"):
    # 1. 读取 JSON 文件
    if not os.path.exists(json_file):
        print(f"错误: 找不到文件 {json_file}")
        return

    with open(json_file, "r", encoding="utf-8") as f:
        try:
            data = json.load(f)
        except json.JSONDecodeError:
            print("错误: JSON 文件格式不正确")
            return

    # 如果 JSON 是字典格式，转换成列表
    if isinstance(data, dict):
        # 假设格式是 {"param_name": {"description": "...", "value": "..."}}
        items = []
        for k, v in data.items():
            item = {"parameter": k}
            item.update(v)
            items.append(item)
    else:
        items = data

    if not items:
        print("JSON 文件中没有数据")
        return

    # 2. 转换成 Markdown 格式
    if output_format == "markdown":
        output_file = json_file.replace(".json", ".md")
        headers = ["参数名称", "当前值", "类型", "描述"]

        with open(output_file, "w", encoding="utf-8") as f:
            f.write(f"# Sysctl 参数详解\n\n")
            f.write(f"| {' | '.join(headers)} |\n")
            f.write(f"| {' | '.join(['---'] * len(headers))} |\n")

            for item in items:
                # 处理可能缺失的字段
                name = item.get("parameter") or item.get("key") or "N/A"
                val = item.get("value", "N/A")
                dtype = item.get("type", "N/A")
                desc = item.get("description", "无描述").replace(
                    "\n", "<br>"
                )  # 保持换行

                f.write(f"| `{name}` | `{val}` | {dtype} | {desc} |\n")

        print(f"成功！已生成 Markdown 文件: {output_file}")

    # 3. 转换成简单的文本对齐格式
    else:
        for item in items:
            print("-" * 60)
            print(f"参数: {item.get('parameter') or item.get('key')}")
            print(f"数值: {item.get('value')}")
            print(f"描述: {item.get('description')}")
        print("-" * 60)


if __name__ == "__main__":
    # 使用你上传的文件名
    convert_json_to_readable(
        "/home/zjz/runtime_config/turningpool/target_machine/sysctl_parameters/sysctl_params_explanations.json",
        output_format="markdown",
    )
