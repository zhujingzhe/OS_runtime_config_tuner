import sys
import json
import os
from pathlib import Path
import time
import subprocess

# === 1. 路径配置 ===
current_file = Path(__file__).resolve()
# 根据文件深度调整: steps -> knowledge_pipeline -> kernel_tuner -> src
project_root = current_file.parents[4]  
sys.path.append(str(project_root / "src"))

try:
    from kernel_tuner.remote.loadconfig import load_remote_config, resolve_remote_settings
    from kernel_tuner.remote.ssh_manager import SSHManager
except ImportError as e:
    print(f"Import Error: {e}")
    sys.exit(1)

OUTPUT_FILE = (
    project_root
    / "data"
    / "knowledge_base"
    / "linux-6.8"
    / "sysctl_params" 
    / "sysctl_params_remote.json"
)

# === 远程执行脚本 (核心逻辑修改) ===
REMOTE_PAYLOAD = r"""
import os
import json
import re

def get_writable_sysctl():
    proc_base = "/proc/sys"
    sysctl_list = []
    
    # 定义需要忽略的模式 (例如一些不稳定的动态设备目录)
    # cdrom 信息通常不涉及内核性能调优
    ignore_patterns = [
        r"^dev\.cdrom", 
        r"^net\.ipv6\.conf\.all\.stable_secret",
    ]

    for root, dirs, files in os.walk(proc_base):
        for file in files:
            full_path = os.path.join(root, file)
            
            # 1. 检查是否可写 (Stat check)
            try:
                # 获取文件状态
                st = os.stat(full_path)
                # 检查所有者是否有写权限 (S_IWUSR)
                # 内核参数通常属于 root，所以检查 owner write 即可
                if not (st.st_mode & 0o200):
                    continue
            except OSError:
                continue

            # 2. 转换为点分格式 key
            # /proc/sys/net/ipv4/ip_forward -> net.ipv4.ip_forward
            rel_path = os.path.relpath(full_path, proc_base)
            key = rel_path.replace("/", ".")
            
            # 3. 过滤特定黑名单
            skip = False
            for pat in ignore_patterns:
                if re.match(pat, key):
                    skip = True
                    break
            if skip:
                continue

            # 4. 读取值
            try:
                with open(full_path, 'r', encoding='utf-8', errors='ignore') as f:
                    value = f.read().strip()
            except (IOError, OSError):
                # 某些文件虽然有写权限，但读取时可能会因为硬件状态报错，跳过
                continue
                
            # 5. 类型推断 (简单的)
            # 将多个空格压缩为一个
            clean_val = re.sub(r'\s+', ' ', value)
            if clean_val.isdigit() or (clean_val.startswith('-') and clean_val[1:].isdigit()):
                val_type = "int"
            elif re.match(r'^[\d\s]+$', clean_val):
                val_type = "int_list"
            else:
                val_type = "string"

            sysctl_list.append({
                "name": key,
                "value": value,
                "type_inferred": val_type,
                "path": full_path # 记录原始路径方便后续操作
            })
            
    return sysctl_list

if __name__ == "__main__":
    try:
        data = get_writable_sysctl()
        print("<<<JSON_START>>>")
        print(json.dumps(data, indent=None)) # 压缩输出
        print("<<<JSON_END>>>")
    except Exception as e:
        err_json = json.dumps({"fatal_error": str(e)})
        print("<<<JSON_START>>>")
        print(err_json)
        print("<<<JSON_END>>>")
"""

def main():
    print("=== 开始远程 Sysctl 参数扫描 (仅过滤可写参数) ===")

    # 1. 加载配置
    try:
        config_data = load_remote_config()
        settings = resolve_remote_settings(config_data)
        
    except Exception as e:
        print(f"配置文件加载或解析失败: {e}")
        return

    # 2. 连接 SSH
    ssh = SSHManager(
        host=settings.host,
        port=settings.port,
        username=settings.username,
        password=settings.password,
        key_filename=settings.key_filename,
    )

    local_payload_path = Path("temp_sysctl_payload.py")
    remote_payload_path = "/tmp/sysctl_scanner_v2.py"

    try:
        print(f"正在连接到 {settings.username}@{settings.host}...")
        ssh.connect()

        # 3. 上传 Payload
        print("上传扫描脚本...")
        with open(local_payload_path, "w", encoding="utf-8") as f:
            f.write(REMOTE_PAYLOAD)
            
        ssh.upload_file(str(local_payload_path), remote_payload_path)

        # 4. 执行
        print("正在遍历 /proc/sys/ 查找可写参数...")
        # 必须使用 sudo=True，因为大多数 /proc/sys 文件只有 root 可写
        cmd = f"sudo python3 {remote_payload_path}"
        result = ssh.exec(cmd, sudo=True)

        # 5. 解析结果
        if result.rc != 0:
            print(f"远程执行失败 (RC={result.rc})")
            print(f"Output: {result.stdout}")
            return
            
        raw_out = result.stdout

        marker_start = "<<<JSON_START>>>"
        marker_end = "<<<JSON_END>>>"

        s_idx = raw_out.find(marker_start)
        e_idx = raw_out.find(marker_end)

        if s_idx == -1 or e_idx == -1:
            print("未找到有效的 JSON 标记。可能是权限不足或 Python 版本问题。")
            print("Output snippet:", raw_out[:200])
            return

        json_str = raw_out[s_idx + len(marker_start) : e_idx].strip()
        data = json.loads(json_str)

        if isinstance(data, dict) and "fatal_error" in data:
            print(f"远程脚本崩溃: {data['fatal_error']}")
            return

        print(f"扫描完成: 筛选出 {len(data)} 个可配置 (Writable) 参数。")

        # 6. 保存
        OUTPUT_FILE.parent.mkdir(parents=True, exist_ok=True)
        with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
            
        print(f"结果已保存至: {OUTPUT_FILE}")

    except Exception as e:
        print(f"执行异常: {e}")
        import traceback
        traceback.print_exc()
        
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
