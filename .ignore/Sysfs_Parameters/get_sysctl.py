import sys
import json
import os
from pathlib import Path

# === 1. 路径配置 ===
# 当前文件深度: runtime_config/knowledge_pool/Sysctl_Parameters/level0/get_sysctl.py
# 向上找 4 层到达项目根目录 runtime_config
project_root = Path(__file__).resolve().parents[3]
sys.path.append(str(project_root))

try:
    from tools.remote.loadconfig import load_remote_config, resolve_remote_settings
    from tools.remote.ssh_manager import SSHManager
except ImportError as e:
    print(f"Import Error: {e}")
    sys.exit(1)

OUTPUT_FILE = (
    project_root
    / "knowledge_pool"
    / "Sysctl_Parameters"
    / "level0"
    / "sysctl_params_remote.json"
)

# === 2. 定义远程 Payload ===
# 使用 sysctl -a 命令获取所有参数，比遍历 /proc/sys 更标准
REMOTE_PAYLOAD = r"""
import subprocess
import json
import sys
import re

def scan_sysctl():
    print("Executing 'sysctl -a'...", file=sys.stderr)
    try:
        # sysctl -a: 列出所有参数
        # 2>/dev/null: 忽略部分无法读取的报错
        # 某些 key 可能包含 = 号，所以 split 时限制次数
        cmd = "sysctl -a 2>/dev/null"
        # 使用 shell=True 以便处理重定向
        result = subprocess.run(cmd, shell=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        
        if result.returncode != 0 and not result.stdout:
            return {"error": f"sysctl failed: {result.stderr}"}
            
        raw_output = result.stdout
    except Exception as e:
        return {"error": str(e)}

    sysctl_list = []
    
    # 简单的正则匹配 "key = value"
    # 注意：某些值可能包含多行或等号，这里处理最标准的情况
    # 典型行: net.ipv4.tcp_fastopen = 1
    
    for line in raw_output.splitlines():
        line = line.strip()
        if not line or " = " not in line:
            continue
            
        key, value = line.split(" = ", 1)
        key = key.strip()
        value = value.strip()
        
        # 简单的类型推断
        val_type = "string"
        
        # 尝试将多个连续空白符合并，以便分析列表
        clean_val = re.sub(r'\s+', ' ', value)
        
        if clean_val.isdigit() or (clean_val.startswith('-') and clean_val[1:].isdigit()):
            val_type = "int"
        elif re.match(r'^[\d\s]+$', clean_val):
            # "0 1 2" 这种整型列表
            val_type = "int_list"
        
        sysctl_list.append({
            "name": key,
            "value": value,
            "type_inferred": val_type
        })
        
    return sysctl_list

if __name__ == "__main__":
    try:
        data = scan_sysctl()
        print("<<<JSON_START>>>")
        print(json.dumps(data, indent=2))
        print("<<<JSON_END>>>")
    except Exception as e:
        # 确保错误也能被捕获
        err_json = json.dumps({"fatal_error": str(e)})
        print("<<<JSON_START>>>")
        print(err_json)
        print("<<<JSON_END>>>")
"""


def main():
    print("=== 开始远程 Sysctl 参数扫描 ===")

    # 1. 加载配置
    cfg = load_remote_config()
    settings = resolve_remote_settings(cfg)

    # 2. 连接 SSH
    ssh = SSHManager(
        host=settings.host,
        port=settings.port,
        username=settings.username,
        password=settings.password,
        key_filename=settings.key_filename,
    )

    local_payload_path = Path("temp_sysctl_payload.py")
    remote_payload_path = "/tmp/sysctl_scanner_v1.py"

    try:
        print(f"正在连接到 {settings.username}@{settings.host}...")
        ssh.connect()

        # 3. 上传 Payload
        print("上传扫描脚本...")
        with open(local_payload_path, "w", encoding="utf-8") as f:
            f.write(REMOTE_PAYLOAD)
        ssh.upload_file(str(local_payload_path), remote_payload_path)

        # 4. 执行
        print("正在执行 sysctl -a...")
        # 不需要 sudo 也可以读取大多数 sysctl 参数，但 sudo 能读到更多受限参数
        result = ssh.exec(f"sudo python3 {remote_payload_path}", sudo=True)

        # 5. 解析
        if result.rc != 0:
            print(f"执行失败 (RC={result.rc})")
            print(result.stderr)
            return

        raw_out = result.stdout
        marker_start = "<<<JSON_START>>>"
        marker_end = "<<<JSON_END>>>"

        s_idx = raw_out.find(marker_start)
        e_idx = raw_out.find(marker_end)

        if s_idx == -1 or e_idx == -1:
            print("未找到有效的 JSON 标记。原始输出片段:")
            print(raw_out[:500])
            return

        json_str = raw_out[s_idx + len(marker_start) : e_idx].strip()
        data = json.loads(json_str)

        if isinstance(data, dict) and "fatal_error" in data:
            print(f"远程脚本报错: {data['fatal_error']}")
            return

        print(f"获取成功: 共找到 {len(data)} 个 Sysctl 参数。")

        # 6. 保存
        OUTPUT_FILE.parent.mkdir(parents=True, exist_ok=True)
        with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
        print(f"结果已保存至: {OUTPUT_FILE}")

    except Exception as e:
        print(f"错误: {e}")
    finally:
        if local_payload_path.exists():
            local_payload_path.unlink()
        try:
            ssh.exec(f"sudo rm {remote_payload_path}", sudo=True)
        except:
            pass
        ssh.close()


if __name__ == "__main__":
    main()
