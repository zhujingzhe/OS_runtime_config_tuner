import sys
import json
import os
from pathlib import Path

# === 1. 路径配置 ===
current_file = Path(__file__).resolve()
src_path = current_file.parents[3]
sys.path.append(str(src_path))

try:
    from kernel_tuner.remote.loadconfig import load_remote_config, resolve_remote_settings
    from kernel_tuner.remote.ssh_manager import SSHManager
except ImportError as e:
    print(f"Import Error: {e}")
    try:
        sys.path.append(str(current_file.parents[4]))
        from src.kernel_tuner.remote.loadconfig import load_remote_config, resolve_remote_settings
        from src.kernel_tuner.remote.ssh_manager import SSHManager
    except ImportError:
        print("Fatal: 无法找到 kernel_tuner 模块。")
        sys.exit(1)

OUTPUT_FILE = (
    current_file.parents[4]
    / "data"
    / "knowledge_base"
    / "linux-6.8"
    / "sysfs_params" 
    / "sysfs_params_remote.json"
)

# === 远程执行脚本 (核心逻辑: 聚合设备索引) ===
REMOTE_PAYLOAD = r"""
import os
import json
import re
import stat

def get_writable_sysfs_aggregated():
    # 定义需要扫描的根目录
    scan_roots = [
        "/sys/devices/system/cpu",        # CPU 
        "/sys/block",                     # Block/IO
        "/sys/class/net",                 # Network
        "/sys/kernel/mm",                 # Memory Management
    ]
    
    # 忽略列表
    ignore_dirs = {
        "holders", "slaves", "trace", "tracing", "debug", "power", "integrity", "uevent"
    }

    # 用于暂存结果的字典
    aggregated_data = {}

    # 正则表达式集合
    # 1. cpu{index}: /cpu0/, /cpu1/
    re_cpu = re.compile(r'/cpu(\d+)/')
    # 2. node{index}: /node0/, /node1/
    re_node = re.compile(r'/node(\d+)/')
    # 3. policy{index}: /cpufreq/policy0/, /cpufreq/policy4/
    re_policy = re.compile(r'/cpufreq/policy(\d+)/')

    for root_scan in scan_roots:
        if not os.path.exists(root_scan):
            continue

        for root, dirs, files in os.walk(root_scan):
            dirs[:] = [d for d in dirs if d not in ignore_dirs and not d.startswith('.')]
            
            for file in files:
                full_path = os.path.join(root, file)

                # 1. 严格检查写权限
                try:
                    st = os.stat(full_path)
                    if not (st.st_mode & 0o200): 
                        continue
                except OSError:
                    continue

                # 2. 尝试读取值
                try:
                    with open(full_path, 'r', encoding='utf-8', errors='ignore') as f:
                        val = f.read(100).strip().replace('\x00', '')
                except (IOError, OSError):
                    continue

                # --- 3. 路径模板化与索引提取 (核心修改) ---
                time_template_path = full_path
                extracted_index = "global"

                # 策略 A: 处理 CPU (cpu0, cpu1...)
                cpu_match = re_cpu.search(full_path)
                if cpu_match:
                    idx = cpu_match.group(1)
                    time_template_path = time_template_path.replace(f"/cpu{idx}/", "/cpu{index}/")
                    extracted_index = idx # 优先使用 cpu index
                
                # 策略 B: 处理 cpufreq policy (policy0, policy4...)
                # 注意：policy 通常位于 /sys/devices/system/cpu/cpufreq/policyX
                policy_match = re_policy.search(full_path)
                if policy_match:
                    p_idx = policy_match.group(1)
                    time_template_path = time_template_path.replace(f"/policy{p_idx}/", "/policy{index}/")
                    # 如果之前没有提取到 index (例如路径里没有 cpuX)，则使用 policyX 作为 index
                    if extracted_index == "global":
                        extracted_index = p_idx
                
                # 策略 C: 处理 NUMA Node
                elif "node" in full_path:
                    node_match = re_node.search(full_path)
                    if node_match:
                        idx = node_match.group(1)
                        time_template_path = time_template_path.replace(f"/node{idx}/", "/node{index}/")
                        if extracted_index == "global": extracted_index = idx

                # 策略 D: Block 设备
                elif root_scan == "/sys/block":
                    parts = full_path.split('/')
                    if len(parts) > 3 and parts[3] in os.listdir("/sys/block"):
                        dev_name = parts[3]
                        time_template_path = time_template_path.replace(f"/sys/block/{dev_name}/", "/sys/block/{index}/")
                        if extracted_index == "global": extracted_index = dev_name
                
                # 策略 E: Net 设备
                elif root_scan == "/sys/class/net":
                    parts = full_path.split('/')
                    if len(parts) > 4: 
                        dev_name = parts[4]
                        time_template_path = time_template_path.replace(f"/sys/class/net/{dev_name}/", "/sys/class/net/{index}/")
                        if extracted_index == "global": extracted_index = dev_name

                # 4. 聚合数据
                if time_template_path not in aggregated_data:
                    val_type = "string"
                    if val.isdigit(): val_type = "int"
                    elif val.lower() in ['0', '1', 'y', 'n', 'on', 'off']: val_type = "bool"
                    elif "[" in val and "]" in val and " " in val: val_type = "selector"

                    aggregated_data[time_template_path] = {
                        "name": os.path.basename(file),
                        "path_template": time_template_path,
                        "example_value": val,
                        "type": val_type,
                        "indices": set()
                    }
                
                if extracted_index != "global":
                    aggregated_data[time_template_path]["indices"].add(extracted_index)

    # 5. 格式化输出
    final_list = []
    for k, v in aggregated_data.items():
        indices_list = sorted(list(v["indices"]))
        index_range = ""
        
        if indices_list:
            # 尝试数字排序
            try:
                if all(str(x).isdigit() for x in indices_list):
                    int_indices = sorted([int(x) for x in indices_list])
                    if len(int_indices) > 1 and int_indices == list(range(int_indices[0], int_indices[-1] + 1)):
                        index_range = f"{int_indices[0]}-{int_indices[-1]}"
                    else:
                        # 超过10个离散值就省略
                        if len(int_indices) > 10:
                            index_range = f"{int_indices[0]}..{int_indices[-1]} (count={len(int_indices)})"
                        else:
                            index_range = ",".join(map(str, int_indices))
                else:
                    index_range = ",".join(indices_list[:5]) + ("..." if len(indices_list)>5 else "")
            except:
                index_range = "mixed"

        entry = {
            "name": v["name"],
            "path": v["path_template"],
            "value_sample": v["example_value"],
            "type_inferred": v["type"],
            "scope": "global" if not indices_list else "per_device",
        }
        if indices_list:
            entry["index_keys"] = indices_list
            entry["index_range_str"] = index_range

        final_list.append(entry)

    return final_list

if __name__ == "__main__":
    try:
        data = get_writable_sysfs_aggregated()
        print("<<<JSON_START>>>")
        print(json.dumps(data, indent=None))
        print("<<<JSON_END>>>")
    except Exception as e:
         err = json.dumps({"fatal_error": str(e)})
         print("<<<JSON_START>>>")
         print(err)
         print("<<<JSON_END>>>")
"""

def main():
    print("=== 开始远程 Sysfs 参数扫描 (包含 policyX 聚合) ===")

    try:
        config_data = load_remote_config()
        settings = resolve_remote_settings(config_data)
    except Exception as e:
        print(f"配置文件错误: {e}")
        return

    ssh = SSHManager(
        host=settings.host,
        port=settings.port,
        username=settings.username,
        password=settings.password,
        key_filename=settings.key_filename,
    )

    local_payload_path = Path("temp_sysfs_payload.py")
    remote_payload_path = "/tmp/sysfs_scanner_agg.py"

    try:
        print(f"正在连接到 {settings.username}@{settings.host}...")
        ssh.connect()

        print("上传脚本...")
        with open(local_payload_path, "w", encoding="utf-8") as f:
            f.write(REMOTE_PAYLOAD)
            
        ssh.upload_file(str(local_payload_path), remote_payload_path)

        print("远程执行...")
        cmd = f"sudo python3 {remote_payload_path}"
        result = ssh.exec(cmd, sudo=True)

        if result.rc != 0:
            print(f"执行失败: {result.stdout}")
            return
            
        raw_out = result.stdout
        marker_start = "<<<JSON_START>>>"
        marker_end = "<<<JSON_END>>>"

        s_idx = raw_out.find(marker_start)
        e_idx = raw_out.find(marker_end)

        if s_idx == -1:
            print("未找到数据。")
            return

        json_str = raw_out[s_idx + len(marker_start) : e_idx].strip()
        data = json.loads(json_str)
        
        OUTPUT_FILE.parent.mkdir(parents=True, exist_ok=True)
        with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
            
        print(f"扫描完成。已将 policyX 等冗余项合并。结果存至: {OUTPUT_FILE}")

    except Exception as e:
        print(f"异常: {e}")
    finally:
        if local_payload_path.exists(): local_payload_path.unlink()
        try: ssh.exec(f"sudo rm {remote_payload_path}", sudo=True)
        except: pass
        ssh.close()

if __name__ == "__main__":
    main()
