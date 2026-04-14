import sys
import os
from pathlib import Path
from dataclasses import asdict

# 自动将项目根目录加入 sys.path
project_root = Path(__file__).resolve().parents[1]
if str(project_root) not in sys.path:
    sys.path.append(str(project_root))

from tools.remote.ssh_manager import SSHManager
from tools.remote.loadconfig import load_remote_config, resolve_remote_settings
from remote_tuning.actuator.grub_controller import GrubController


def main():
    # 1. 加载配置
    config = load_remote_config()
    remote_settings = resolve_remote_settings(config)

    # 2. 连接 SSH
    # Convert dataclass to dict for unpacking
    ssh_params = asdict(remote_settings)
    # Remove extra keys that SSHManager doesn't accept
    ssh_params.pop("remote_kernel_dir", None)

    ssh = SSHManager(**ssh_params)
    try:
        ssh.connect()
        print(f"[Main] Connected to {remote_settings.host}")

        # 3. 初始化 Grub 控制器
        actuator = GrubController(ssh)

        # 4. 执行一键配置逻辑
        # 这将修改 /etc/default/grub, /etc/grub.d/40_custom 并执行 update-grub
        actuator.setup_one_shot_boot_env()

        print("\n[Success] One-shot environment is now configured.")
        print(
            "Now you can use actuator.apply_via_grub_reboot(params) in your tuning scripts."
        )

    except Exception as e:
        print(f"[Error] {e}")
    finally:
        ssh.close()


if __name__ == "__main__":
    main()
