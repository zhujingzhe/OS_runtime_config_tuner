import sys
import os
from pathlib import Path

# 将项目根目录添加到 sys.path 以便导入 tools 模块
# 当前文件: /home/zjz/runtime_config/remote_tuning/evaluation/test.py
# 项目根目录: /home/zjz/runtime_config
project_root = Path(__file__).resolve().parents[2]
if str(project_root) not in sys.path:
    sys.path.append(str(project_root))

try:
    from tools.remote.loadconfig import load_remote_config, resolve_remote_settings
    from tools.remote.ssh_manager import SSHManager
except ImportError as e:
    print(f"Error importing modules: {e}")
    print(f"sys.path: {sys.path}")
    sys.exit(1)


def main():
    # 1. 加载远程配置
    print("Loading remote configuration...")
    config_dict = load_remote_config()
    if not config_dict:
        print(
            "Error: Could not load remote configuration. Please check tools/remote/remote_config.json or AUTO_OS_REMOTE_CONFIG env var."
        )
        return

    try:
        settings = resolve_remote_settings(config_dict)
    except ValueError as e:
        print(f"Configuration error: {e}")
        return

    print(f"Target: {settings.username}@{settings.host}:{settings.port}")

    # 2. 初始化 SSH Manager
    ssh = SSHManager(
        host=settings.host,
        port=settings.port,
        username=settings.username,
        password=settings.password,
        key_filename=settings.key_filename,
        connect_timeout=settings.connect_timeout,
    )

    try:
        # 3. 连接
        print("Connecting...")
        ssh.connect()
        print("Connected successfully.")

        # 4. 执行测评命令
        # ab -n 1000000 -c 50 -k http://localhost/
        cmd = "ab -n 1000000 -c 50 -k http://localhost/"
        print(f"Running benchmark command: {cmd}")

        # stream=True 允许实时查看输出（如果命令有实时输出的话）
        # 注意：ab 命令通常在运行结束后才输出统计信息，除非有错误发生
        result = ssh.exec(cmd, stream=True)

        if result.rc == 0:
            print("\nBenchmark finished successfully.")
        else:
            print(f"\nBenchmark failed with return code {result.rc}")
            # 如果 stream=True，输出已经被打印。如果需要再次检查，可以查看 result.stdout

    except Exception as e:
        print(f"An error occurred during execution: {e}")
    finally:
        ssh.close()
        print("Connection closed.")


if __name__ == "__main__":
    main()
