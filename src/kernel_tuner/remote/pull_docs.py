import json
import os
import stat
import paramiko
from pathlib import Path

# 配置路径
CONFIG_FILE = Path("/home/zjz/runtime_config/tools/remote/remote_config.json")
REMOTE_DOC_PATH = "/usr/src/linux-headers-6.8.0-90-generic/Documentation/"
LOCAL_DOC_PATH = Path("/home/zjz/runtime_config/knowledge_pool/targetKernel/6.8")


def load_config(config_path):
    with open(config_path, "r") as f:
        config = json.load(f)
    return config.get("ssh", {})


def download_dir_recursive(sftp, remote_dir, local_dir):
    """递归通过 SFTP 下载目录"""
    if not os.path.exists(local_dir):
        os.makedirs(local_dir)
        print(f"创建本地目录: {local_dir}")

    try:
        # 获取远程目录列表
        dir_items = sftp.listdir_attr(remote_dir)
    except IOError as e:
        print(f"无法访问远程目录 {remote_dir}: {e}")
        return

    for item in dir_items:
        remote_path = f"{remote_dir.rstrip('/')}/{item.filename}"
        local_path = os.path.join(local_dir, item.filename)

        if stat.S_ISDIR(item.st_mode):
            # 如果是目录，递归下载
            download_dir_recursive(sftp, remote_path, local_path)
        else:
            # 如果是文件，直接下载
            try:
                # 检查文件是否已存在且大小一致，跳过以节省时间
                if os.path.exists(local_path):
                    local_size = os.path.getsize(local_path)
                    if local_size == item.st_size:
                        # print(f"跳过已存在文件: {item.filename}")
                        continue

                print(f"正在下载: {item.filename}")
                sftp.get(remote_path, local_path)
            except Exception as e:
                print(f"下载文件失败 {remote_path}: {e}")


def main():
    # 1. 读取配置
    if not CONFIG_FILE.exists():
        print(f"错误: 找不到配置文件 {CONFIG_FILE}")
        return

    ssh_config = load_config(CONFIG_FILE)

    host = ssh_config.get("host")
    port = ssh_config.get("port", 22)
    username = ssh_config.get("username")
    password = ssh_config.get("password")

    print(f"正在连接到 {username}@{host}:{port} ...")

    # 2. 建立 SSH 连接
    transport = paramiko.Transport((host, port))
    try:
        transport.connect(username=username, password=password)
        sftp = paramiko.SFTPClient.from_transport(transport)

        print(f"开始同步远程 {REMOTE_DOC_PATH} -> 本地 {LOCAL_DOC_PATH}")
        download_dir_recursive(sftp, REMOTE_DOC_PATH, str(LOCAL_DOC_PATH))

        print("\n传输完成！")

    except Exception as e:
        print(f"连接或传输过程中出错: {e}")
    finally:
        if "sftp" in locals():
            sftp.close()
        transport.close()


if __name__ == "__main__":
    main()
