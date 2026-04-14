import sys
import os
import time
from pathlib import Path
from dataclasses import asdict

# ================= 配置区域 =================
# 在这里定义你想要注入的内核参数
# Key 是参数名，Value 是参数值。如果是 Flag (如 quiet)，Value 设为 "" 或 None
TARGET_PARAMS = {
    "mitigations": "off",  # 关闭 CPU 漏洞缓解措施（提升性能）
    "audit": "0",  # 关闭内核审计
    "nfs.nfs4_disable_idmapping": "1",  # 示例参数
}

# ===========================================

# 自动将项目根目录加入 sys.path 以便导入 tools
project_root = Path(__file__).resolve().parents[1]
if str(project_root) not in sys.path:
    sys.path.append(str(project_root))

from tools.remote.ssh_manager import SSHManager
from tools.remote.loadconfig import load_remote_config, resolve_remote_settings
from remote_tuning.actuator.grub_controller import GrubController
from remote_tuning.evaluation.benchmark import ApacheBenchmark


def run_benchmark(ssh):
    """
    使用 Apache Benchmark (ab) 进行测试
    """
    print("\n" + "=" * 40)
    print("[Benchmark] Starting Apache Benchmark phase...")
    print("=" * 40)

    # 1. 检查目标机是否有 ab 工具，没有则尝试安装
    res = ssh.exec("which ab")
    if res.rc != 0:
        print("[Benchmark] 'ab' not found. Trying to install apache2-utils...")
        ssh.exec(
            "sudo apt-get update && sudo apt-get install -y apache2-utils", sudo=True
        )

    # 2. 确保 web 服务正在运行 (如果是针对 localhost 测试)
    # 这里假设目标机已经跑着 apache 或 nginx
    check_http = ssh.exec("curl -I http://localhost/")
    if check_http.rc != 0:
        print("[Warn] Web server seems not responding on http://localhost/")
        # 如果需要，可以尝试启动服务: ssh.exec("sudo systemctl start apache2", sudo=True)

    # 3. 实例化并执行测试
    evaluator = ApacheBenchmark(ssh)
    rps = evaluator.run()

    if rps > 0:
        print(f"\n[Benchmark] Success! Score: {rps:.2f} Requests/sec")
    else:
        print("\n[Benchmark] Failed to get valid RPS score.")

    print("=" * 40)


def main():
    # 1. 加载配置
    config = load_remote_config()
    remote_settings = resolve_remote_settings(config)

    # 2. 连接 SSH
    ssh_params = asdict(remote_settings)
    ssh_params.pop("remote_kernel_dir", None)
    ssh = SSHManager(**ssh_params)

    try:
        ssh.connect()
        print(f"[Main] Connected to target {remote_settings.host}...")

        # 3. 初始化控制执行器
        actuator = GrubController(ssh)

        # 4. 应用内核参数并重启 (使用更安全的 grub-reboot 方案)
        # 如果你之前运行过 setup_grub_env.py，这里可以直接使用 apply_via_grub_reboot
        actuator.apply_via_grub_reboot(TARGET_PARAMS)

        # 5. 回到这里时，系统已经完成了“一次性”重启
        # 我们可以进行后续的 Benchmark

        # 6. 验证参数是否生效
        print("\n[Main] Verifying active kernel parameters...")
        res = ssh.exec("cat /proc/cmdline")
        current_cmdline = res.stdout.strip()
        print(f"[Main] /proc/cmdline: {current_cmdline}")

        missing = []
        for k, v in TARGET_PARAMS.items():
            expected_token = f"{k}={v}" if v else k
            if expected_token not in current_cmdline:
                missing.append(expected_token)

        if missing:
            print(f"[Warn] The following parameters seem missing: {missing}")
            print(
                "       (This might be due to kernel overriding or grub config issues)"
            )
        else:
            print("[Success] All injected parameters are present.")

        # 7. 运行 Benchmark
        run_benchmark(ssh)

        print("\n[Main] Test cycle completed successfully.")
        print(
            "[Tip] Safe mode: Any issue? Just manually reboot the machine to return to original safe configuration."
        )

    except Exception as e:
        print(f"\n[Error] An error occurred: {e}")
        import traceback

        traceback.print_exc()
    finally:
        ssh.close()


if __name__ == "__main__":
    main()
