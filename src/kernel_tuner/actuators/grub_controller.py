import time
import socket
from ..remote.ssh_manager import SSHManager


class GrubController:
    def __init__(self, ssh_client: SSHManager):
        self.ssh = ssh_client

    def _ensure_kexec_tools(self):
        """Check for kexec-tools and install if missing."""
        print("[Actuator] Checking for kexec-tools...")
        # Check if kexec binary exists
        res = self.ssh.exec("which kexec")
        if res.rc == 0:
            return

        print("[Actuator] kexec not found. Installing kexec-tools...")
        # Try apt (Debian/Ubuntu)
        res = self.ssh.exec(
            "sudo apt-get update && sudo apt-get install -y kexec-tools", sudo=True
        )
        if res.rc != 0:
            # Fallback to yum/dnf (RHEL/CentOS)
            res = self.ssh.exec("sudo yum install -y kexec-tools", sudo=True)
            if res.rc != 0:
                raise RuntimeError(
                    "Failed to install kexec-tools. Please install it manually on the target."
                )

    def _get_base_cmdline(self) -> str:
        """Extract 'root=UUID=...' and 'ro' from current running kernel."""
        res = self.ssh.exec("cat /proc/cmdline")
        if res.rc != 0:
            raise RuntimeError("Failed to read /proc/cmdline")

        current_args = res.stdout.strip().split()
        keep_args = []
        for arg in current_args:
            # 保留 root 设备、读写权限等关键参数
            if arg.startswith("root=") or arg == "ro" or arg == "rw":
                keep_args.append(arg)
            # 保留可能存在的 console 设置（方便调试）
            if arg.startswith("console="):
                keep_args.append(arg)

        # [关键修改]
        # 1. 去掉 "quiet splash"：我们要看到内核日志，防止卡在 Logo 后面不知道发生了什么
        # 2. 加上 "3"：强制新内核进入 Runlevel 3 (纯文本模式)，不启动图形界面
        # 3. 加上 "systemd.unit=multi-user.target"：双重保险，确保 systemd 不启动 GUI
        return " ".join(keep_args) + " 3 systemd.unit=multi-user.target"

    def generate_cmdline(self, params: dict) -> str:
        # 将字典转换为 key=value 字符串
        # 例如: {"audit": "0", "mitigations": "off"} -> "audit=0 mitigations=off"
        parts = []
        for k, v in params.items():
            if v is None or v == "":
                parts.append(k)
            else:
                parts.append(f"{k}={v}")

        # 加上一些必须的默认参数 (如 quiet splash)
        base_params = "quiet splash"
        return f'GRUB_CMDLINE_LINUX_DEFAULT="{base_params} {" ".join(parts)}"'

    def setup_one_shot_boot_env(self):
        """
        [One-Shot 方案] 自动化初始环境配置：
        1. 设置 GRUB_DEFAULT=saved
        2. 自动生成 /etc/grub.d/40_custom 入口
        """
        print("[Actuator] Preparing One-Shot boot environment...")

        # 1. 开启 GRUB 记忆功能
        self.ssh.exec(
            "sudo sed -i 's/GRUB_DEFAULT=.*/GRUB_DEFAULT=saved/' /etc/default/grub",
            sudo=True,
        )

        # 2. 获取当前的 linux 和 initrd 启动配置 (根据你提供的 grep 结果)
        # 我们在这里使用更健壮的自动提取逻辑，确保 UUID 和版本匹配
        print("[Actuator] Extracting current boot template...")
        res = self.ssh.exec(
            'grep -P "^\\tlinux|^\\tinitrd" /boot/grub/grub.cfg | head -n 2'
        )
        if res.rc != 0:
            raise RuntimeError("Failed to extract boot info from grub.cfg")

        boot_lines = res.stdout.strip().split("\n")
        if len(boot_lines) < 2:
            raise RuntimeError(f"Unexpected grub.cfg format: {res.stdout}")

        linux_line = boot_lines[
            0
        ].strip()  # e.g., linux /boot/vmlinuz... root=UUID=... ro
        initrd_line = boot_lines[1].strip()  # e.g., initrd /boot/initrd...

        # 3. 构造 40_custom 内容
        custom_entry = f"""#!/bin/sh
exec tail -n +3 $0
menuentry 'AutoTuning Kernel' {{
    # 加载动态参数文件
    load_env -f /boot/grub/grubenv_tuning
    # 注入原始配置 + 动态变量
    {linux_line} $tuning_params
    {initrd_line}
}}
"""
        print("[Actuator] Updating /etc/grub.d/40_custom...")
        escaped_content = custom_entry.replace("'", "'\\''")
        self.ssh.exec(
            f"echo '{escaped_content}' | sudo tee /etc/grub.d/40_custom > /dev/null",
            sudo=True,
        )
        self.ssh.exec("sudo chmod +x /etc/grub.d/40_custom", sudo=True)

        # 4. 更新 GRUB
        print("[Actuator] Running update-grub (this may take a while)...")
        self.ssh.exec("sudo update-grub", sudo=True)
        print("[Actuator] One-shot environment ready.")

    def apply_via_grub_reboot(self, params: dict):
        """
        [One-Shot 方案] 触发一次性测试启动
        """
        # 1. 准备参数字符串
        param_parts = []
        for k, v in params.items():
            if v is None or v == "":
                param_parts.append(k)
            else:
                param_parts.append(f"{k}={v}")

        # 强制加入文本模式参数保护，避免 GUI 干扰
        param_parts.extend(["3", "systemd.unit=multi-user.target"])
        param_str = " ".join(param_parts)

        # 2. 注入参数到 grubenv_tuning
        env_file = "/boot/grub/grubenv_tuning"
        # 修复：先初始化环境文件 (create)，确保它是 1024 字节的标准格式
        self.ssh.exec(f"sudo grub-editenv {env_file} create", sudo=True)
        self.ssh.exec(
            f"sudo grub-editenv {env_file} set tuning_params=' {param_str}'", sudo=True
        )

        # 3. 设置下一次引导到我们的测试入口
        print(f"[Actuator] Requesting one-shot boot with params: {param_str}")
        res = self.ssh.exec("sudo grub-reboot 'AutoTuning Kernel'", sudo=True)
        if res.rc != 0:
            raise RuntimeError(
                "grub-reboot failed. Did you run setup_one_shot_boot_env() first?"
            )

        # 4. 重启
        print("[Actuator] Triggering system reboot...")
        try:
            self.ssh.exec("sync", sudo=True)
            self.ssh.exec("sudo reboot", sudo=True)
        except Exception:
            pass

        # 5. 等待系统回归：每10秒重连一次，最多6次
        self._wait_for_reboot_with_retries(initial_sleep_s=10, retry_sleep_s=10, max_attempts=6)
        print("[Actuator] Target back online. Verifying parameters...")

        # 验证结果
        check = self.ssh.exec("cat /proc/cmdline")
        print(f"[Actuator] Current cmdline: {check.stdout.strip()}")

    def _wait_for_reboot_with_retries(
        self,
        initial_sleep_s: int = 10,
        retry_sleep_s: int = 10,
        max_attempts: int = 6,
    ) -> None:
        host = self.ssh.host
        port = self.ssh.port

        self.ssh.close()
        time.sleep(max(0, initial_sleep_s))

        attempts = max(1, int(max_attempts))
        for attempt in range(1, attempts + 1):
            try:
                sock = socket.create_connection((host, port), timeout=3)
                sock.close()
                self.ssh.connect()
                return
            except Exception:
                print(f"[Actuator] reconnect attempt {attempt}/{attempts} failed, retrying in {max(1, retry_sleep_s)}s...")
                if attempt < attempts:
                    time.sleep(max(1, retry_sleep_s))

        total_wait = max(0, initial_sleep_s) + max(0, attempts - 1) * max(1, retry_sleep_s)
        raise TimeoutError(
            f"reboot_retry_exhausted: target did not come back after {attempts} attempts "
            f"(interval={max(1, retry_sleep_s)}s, waited~{total_wait}s)"
        )
