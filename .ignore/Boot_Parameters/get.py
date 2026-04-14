import re
import json
import glob

# 1. 自动定位 Ubantu下的文档路径
try:
    file_path = glob.glob("/usr/share/doc/kernel-doc-*/Documentation/admin-guide/kernel-parameters.txt")[0]
except IndexError:
    print("Error: 未找到 kernel-parameters.txt，请先安装 kernel-doc")
    exit(1)

# 2. 正则匹配参数定义 (行首的 "  key=value" 格式)
# 匹配逻辑：以空格/Tab开头，紧接参数名，通常后面跟着 = 或空格
param_pattern = re.compile(r'^\s+([a-zA-Z0-9_\-\.]+)(?:=.*)?$')

all_params = []

with open(file_path, 'r', encoding='utf-8') as f:
    lines = f.readlines()
    
    current_param = None
    
    for line in lines:
        # 跳过空行和极短行
        if len(line.strip()) < 2:
            continue
            
        match = param_pattern.match(line)
        if match:
            # 这是一个参数定义行
            key = match.group(1)
            # 过滤掉显然不是参数的行 (比如纯描述文本)
            if len(key) > 1 and not key.startswith("See"): 
                current_param = {"name": key, "raw_text": line.strip()}
                all_params.append(current_param)
        elif current_param:
            # 这是上一行参数的描述补充
            current_param["raw_text"] += " " + line.strip()

# 3. 输出结果
print(f"总共提取到 {len(all_params)} 个文档化参数")
# 打印前10个示例
print(json.dumps(all_params[:10], indent=2))

# 保存到文件供您分析
with open('boot_params_doc.json', 'w') as f:
    json.dump(all_params, f, indent=2)