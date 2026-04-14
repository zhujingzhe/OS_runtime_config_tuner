import sys
import json
import os
from pathlib import Path

# === 1. 路径配置 ===
# 当前文件深度: runtime_config/knowledge_pool/Sysctl_Parameters/level0/get.py
# 向上找 4 层到达项目根目录 runtime_config
project_root = Path(__file__).resolve().parents[3]
sys.path.append(str(project_root))

try:
    from tools.remote.loadconfig import load_remote_config, resolve_remote_settings
    from tools.remote.ssh_manager import SSHManager
except ImportError as e:
    print(f"Import Error: {e}")
    print("请确保在正确的项目环境下运行脚本。")
    sys.exit(1)

OUTPUT_FILE = (
    project_root
    / "knowledge_pool"
    / "Sysfs_Parameters"
    / "level0"
    / "sysfs_tunables_remote.json"
)

# === 2. 定义要在远程机器上执行的 Python 代码 ===
# 注意：这是一个字符串，会被写入文件并上传
REMOTE_PAYLOAD = r"""
import os
import json
import sys
import stat
import re

# 扫描根节点
SCAN_ROOTS = [
    # "/proc/sys",                    # 已移至 Sysctl 扫描器处理
    "/sys/devices/system/cpu",        # CPU 性能
    "/sys/block",                     # IO 调度
    "/sys/kernel/mm",                 # 内存管理
    "/sys/class/net",                 # 网络设备
    "/sys/module"                     # 模块参数
]

# 忽略的目录关键词（防止死循环或卡死）
EXCLUDE_DIRS = {
    "debug", "tracing", "security", "bpf", "fs", "driver", "power", "uevent",
    "sections", "notes", "holders", "slaves", "integrity"
}

def is_writable(path):
    try:
        # 严格检查文件权限位: 是否拥有者(root)有写权限 (S_IWUSR)
        # 很多 sysfs 文件即使 root 也是只读的，必须看 mode
        st = os.stat(path)
        return bool(st.st_mode & stat.S_IWUSR)
    except OSError:
        return False

def get_content(path):
    try:
        # sysfs文件读取可能会阻塞，不仅要处理IOError，还要设置超时或者小心读取
        # 这里为了简单，只读取前1KB，且避免读取二进制
        with open(path, 'r', errors='ignore') as f:
            content = f.read(1024).strip()
            # 某些文件可能包含空字符
            return content.replace('\x00', '')
    except Exception:
        return None

def find_available_options(path, filename, siblings):
    '''尝试寻找当前参数的可选值空间'''
    
    # 策略 1: 寻找同名的 *_available 文件
    # 例如 scaling_governor -> scaling_available_governors
    # 或 energy_perf_bias -> energy_perf_bias_available_indexes (罕见)
    
    candidates = [
        f"{filename}_available",
        f"{filename}s_available",
        f"available_{filename}",
        f"{filename}_available_governors" # 特例
    ]
    
    # 移除文件扩展名再试一次 (虽然 sysfs 通常没有扩展名)
    base_name = filename.split('.')[0]
    if base_name != filename:
        candidates.append(f"{base_name}_available")

    for cand in candidates:
        if cand in siblings:
            content = get_content(os.path.join(os.path.dirname(path), cand))
            if content:
                # 通常是空格分隔的列表
                return {"type": "discrete", "options": content.split()}

    # 策略 2: 检查自身内容格式
    # 很多 sysfs 参数像这样: [mq-deadline] kyber bfq none
    content = get_content(path)
    if content and '[' in content and ']' in content:
        # 提取所有选项
        options = re.findall(r'(\[?[\w\.-]+\]?)', content)
        clean_opts = [o.strip('[]') for o in options]
        return {"type": "discrete", "options": clean_opts, "current_selection": [o for o in clean_opts if f"[{o}]" in content]}

    return None

def scan_tree():
    results = []
    
    for root_dir in SCAN_ROOTS:
        if not os.path.exists(root_dir):
            continue
            
        print(f"Scanning {root_dir}...", file=sys.stderr)
        
        for dirpath, dirnames, filenames in os.walk(root_dir):
            # 过滤目录
            dirnames[:] = [d for d in dirnames if d not in EXCLUDE_DIRS and not d.startswith('.')]
            
            # 保存当前目录下的文件名集合，方便查找 available 文件
            files_set = set(filenames)
            
            for f in filenames:
                full_path = os.path.join(dirpath, f)
                
                # 跳过非普通文件 (如 socket, pipe) - os.walk 也可以遍历链接，sysfs 中大量链接
                # 我们只关心文件，且要是可写的
                if not is_writable(full_path):
                    continue

                # 读取当前值
                val = get_content(full_path)
                if val is None:
                    continue # 读不出来的也不要了

                # 尝试推断参数空间
                space = find_available_options(full_path, f, files_set)
                
                # 如果没有显式的 space，尝试根据值推断类型
                if space is None:
                    if val.isdigit():
                        space = {"type": "int", "range": "unknown"}
                    elif val.lower() in ['y', 'n', '1', '0', 'on', 'off']:
                        space = {"type": "bool"}
                    else:
                        space = {"type": "string"}

                results.append({
                    "path": full_path,
                    "name": f,
                    "value": val,
                    "space": space,
                    "category": root_dir # 简单的分类标记
                })
                
    return results

if __name__ == "__main__":
    try:
        data = scan_tree()
        print("<<<JSON_START>>>")
        print(json.dumps(data, indent=2))
        print("<<<JSON_END>>>")
    except Exception as e:
        print(f"REMOTE_EXECUTION_ERROR: {str(e)}")
        sys.exit(1)
"""


def main():
    print("=== 开始远程 Sysfs 参数扫描 ===")

    # 1. 加载配置
    cfg = load_remote_config()
    if not cfg:
        print("错误: 无法加载远程配置 (remote_config.json)")
        return

    try:
        settings = resolve_remote_settings(cfg)
    except ValueError as e:
        print(f"配置错误: {e}")
        return

    # 2. 连接 SSH
    ssh = SSHManager(
        host=settings.host,
        port=settings.port,
        username=settings.username,
        password=settings.password,
        key_filename=settings.key_filename,
    )

    local_payload_path = Path("temp_scanner_payload.py")
    remote_payload_path = "/tmp/sysfs_scanner_v1.py"

    try:
        print(f"正在连接到 {settings.username}@{settings.host}...")
        ssh.connect()

        # 3. 生成并上传 Payload 脚本
        print("生成扫描脚本 Payload...")
        with open(local_payload_path, "w", encoding="utf-8") as f:
            f.write(REMOTE_PAYLOAD)

        print("上传脚本到远程机器...")
        ssh.upload_file(str(local_payload_path), remote_payload_path)

        # 4. 远程执行
        print("正在执行远程扫描 (可能需要几秒钟)...")
        # 必须用 sudo 执行，否则 os.access(W_OK) 会因为权限不足返回 False
        result = ssh.exec(f"sudo python3 {remote_payload_path}", sudo=True)

        if result.rc != 0:
            print("远程脚本执行失败:")
            print(result.stdout)
            return

        # 5. 解析结果
        try:
            # 清洗输出：寻找 JSON 的起止点（防止 sudo 产生额外噪音）
            raw_out = result.stdout.strip()

            # 使用更明确的标记来切割
            start_marker = "<<<JSON_START>>>"
            end_marker = "<<<JSON_END>>>"

            start_idx = raw_out.find(start_marker)
            end_idx = raw_out.find(end_marker)

            if start_idx != -1 and end_idx != -1:
                # 提取标记中间的内容
                json_str = raw_out[start_idx + len(start_marker) : end_idx].strip()
            else:
                # 备用方案：寻找 '[' 和 ']'
                print("警告: 未找到明确的 JSON 标记，尝试模糊匹配...")
                start = raw_out.find("[")
                end = raw_out.rfind("]") + 1
                if start == -1 or end <= start:
                    print("未在输出中找到有效的 JSON 数据")
                    print("原始输出:", raw_out)
                    return
                json_str = raw_out[start:end]

            data = json.loads(json_str)

            print(f"扫描成功！获取到 {len(data)} 个参数。")

            # 6. 保存到本地
            OUTPUT_FILE.parent.mkdir(parents=True, exist_ok=True)
            with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2)
            print(f"结果已保存至: {OUTPUT_FILE}")

        except json.JSONDecodeError as e:
            print(f"JSON 解析失败: {e}")
            print("原始输出片段:", raw_out[:200])

    except Exception as e:
        print(f"发生未预期的错误: {e}")
    finally:
        # 清理临时文件
        if local_payload_path.exists():
            local_payload_path.unlink()
        try:
            ssh.exec(f"sudo rm {remote_payload_path}", sudo=True)
        except:
            pass
        ssh.close()
        print("连接已关闭。")


if __name__ == "__main__":
    main()
