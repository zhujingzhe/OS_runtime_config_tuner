import sys
import os
import json
import re
import requests
from pathlib import Path

# 自动将项目根目录加入 sys.path
project_root = Path(__file__).resolve().parents[3]
print("project_root =", project_root)
print("sys.path(before) =", sys.path)
if str(project_root) not in sys.path:
    sys.path.insert(0, str(project_root))

from tools.remote.ssh_manager import SSHManager
from tools.remote.loadconfig import load_remote_config, resolve_remote_settings

# 输出文件配置
CURRENT_DIR = Path(__file__).parent
RAW_TEXT_FILE = CURRENT_DIR / "kernel-parameters.txt"
JSON_OUTPUT_FILE = CURRENT_DIR / "boot_params.json"


def get_remote_kernel_version():
    """连接远程机器并获取内核版本"""
    print("正在连接远程机器获取内核版本...")
    cfg = load_remote_config()
    if not cfg:
        raise RuntimeError("无法加载远程配置 (remote_config.json)")

    settings = resolve_remote_settings(cfg)
    ssh = SSHManager(
        host=settings.host,
        port=settings.port,
        username=settings.username,
        password=settings.password,
        key_filename=settings.key_filename,
    )

    try:
        ssh.connect()
        res = ssh.exec("uname -r")
        if res.rc != 0:
            raise RuntimeError(f"获取内核版本失败: {res.stderr}")

        full_version = res.stdout.strip()
        print(f"远程内核完整版本: {full_version}")
        return full_version
    finally:
        ssh.close()


def construct_download_url(full_version):
    """根据内核版本构造 kernel-parameters.txt 的下载链接 (优先使用 GitHub Mirror)"""
    # 提取 major.minor 版本
    match = re.match(r"^(\d+\.\d+)", full_version)
    if not match:
        return "https://raw.githubusercontent.com/torvalds/linux/master/Documentation/admin-guide/kernel-parameters.txt"

    tag = f"v{match.group(1)}"
    # GitHub 的 Raw 地址
    return f"https://raw.githubusercontent.com/torvalds/linux/{tag}/Documentation/admin-guide/kernel-parameters.txt"


def download_docs(url, save_path):
    """下载文件"""
    print(f"正在从以下地址下载文档:\n{url}")
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36"
    }
    try:
        response = requests.get(url, headers=headers, timeout=10)
        response.raise_for_status()

        with open(save_path, "w", encoding="utf-8") as f:
            f.write(response.text)
        print(f"下载成功，已保存至: {save_path}")
        return True
    except Exception as e:
        print(f"下载失败: {e}")
        return False


def parse_kernel_parameters(file_path):
    """
    解析 kernel-parameters.txt
    规则：只有以 1 个 Tab 开头且紧跟字母/数字的行才被视为新参数定义项。
    """
    print("开始解析参数文件...")
    params = []
    current_param = None

    with open(file_path, "r", encoding="utf-8") as f:
        lines = f.readlines()

    # Regex 说明：
    # ^\t          : 必须以一个 Tab 开头
    # ([a-zA-Z0-9_\-\.]+(=[^\s]*)?) : 参数名 (Group 1)
    # (?:\s+\[(.*?)\])? : 可选的 Tags (Group 3)
    # \s*(.*)      : 同行随后的描述 (Group 4)
    param_pattern = re.compile(
        r"^\t([a-zA-Z0-9_\-\.]+(=[^\s]*)?)(?:\s+\[(.*?)\])?\s*(.*)"
    )

    for line in lines:
        # 必须保留原始行以检查开头的 Tab，但去掉行尾换行符
        line_raw = line.rstrip("\n\r")
        if not line_raw.strip():
            continue

        match = param_pattern.match(line_raw)

        if match:
            # 这是一个新参数
            if current_param:
                params.append(current_param)

            param_name = match.group(1)
            tags_str = match.group(3)
            tags = [t.strip() for t in tags_str.split(",")] if tags_str else []
            inline_desc = match.group(4).strip() if match.group(4) else ""

            current_param = {
                "name": param_name,
                "tags": tags,
                "description": inline_desc,
            }
        else:
            # 这不是新参数行，属于上一个参数的描述信息
            if current_param:
                current_param["description"] += " " + line_raw.strip()
            else:
                pass

    if current_param:
        params.append(current_param)

    return params


def main():
    # 1. 获取远程内核版本
    try:
        kernel_version = get_remote_kernel_version()
    except Exception as e:
        print(f"获取远程内核版本出错: {e}")
        return

    # 2. 检查本地文件是否存在
    if RAW_TEXT_FILE.exists() and RAW_TEXT_FILE.stat().st_size > 0:
        print(f"本地已存在参数文档: {RAW_TEXT_FILE}，跳过下载。")
    else:
        # 3. 构造下载链接并下载
        url = construct_download_url(kernel_version)
        success = download_docs(url, RAW_TEXT_FILE)
        if not success:
            print("尝试使用 GitHub master 分支作为备选...")
            fallback_url = "https://raw.githubusercontent.com/torvalds/linux/master/Documentation/admin-guide/kernel-parameters.txt"
            if not download_docs(fallback_url, RAW_TEXT_FILE):
                print("下载彻底失败，无法生成 JSON。")
                return

    # 4. 解析并生成 JSON
    try:
        data = parse_kernel_parameters(RAW_TEXT_FILE)
        print(f"解析完成，共提取 {len(data)} 个参数。")

        with open(JSON_OUTPUT_FILE, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)

        print(f"JSON 列表已生成: {JSON_OUTPUT_FILE}")
    except Exception as e:
        print(f"解析过程出错: {e}")


if __name__ == "__main__":
    main()
