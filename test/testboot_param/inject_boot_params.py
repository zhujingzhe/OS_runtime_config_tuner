#!/usr/bin/env python3
"""
Boot参数注入脚本
读取 boot_params.txt 文件中的参数并注入到远程实验机
自动重启远程实验机并运行Apache Bench测试

复用现有实现:
- src/kernel_tuner/remote/loadconfig.py
- src/kernel_tuner/remote/ssh_manager.py
- src/kernel_tuner/actuators/grub_controller.py
- src/kernel_tuner/core/evaluation/benchmark.py
"""

import sys
from pathlib import Path

# 添加src目录到Python路径
sys.path.insert(0, str(Path(__file__).parent.parent.parent / "src"))

from kernel_tuner.remote.loadconfig import load_remote_config, resolve_remote_settings
from kernel_tuner.remote.ssh_manager import SSHManager
from kernel_tuner.actuators.grub_controller import GrubController
from kernel_tuner.core.evaluation.benchmark import ApacheBenchmark


# 配置文件路径
PARAM_FILE = Path(__file__).parent / "boot_params.txt"


def create_ssh() -> SSHManager:
    """创建SSH连接到远程实验机"""
    cfg = load_remote_config()
    print(f"📋 远程配置: {cfg}")

    settings = resolve_remote_settings(cfg)
    print(f"📋 连接信息:")
    print(f"   主机: {settings.host}:{settings.port}")
    print(f"   用户: {settings.username}")
    print(f"   超时: {settings.connect_timeout}")

    ssh = SSHManager(
        host=settings.host,
        port=settings.port,
        username=settings.username,
        password=settings.password,
        key_filename=settings.key_filename,
        connect_timeout=settings.connect_timeout,
    )

    print("🔗 正在连接...")
    ssh.connect()
    print("✅ 连接成功")

    # 测试连接
    res = ssh.exec("echo 'connection test'")
    if res.rc == 0:
        print(f"✅ 远程命令响应: {res.stdout.strip()}")

    return ssh


def read_params():
    """从配置文件读取参数"""
    if not PARAM_FILE.exists():
        print(f"❌ 配置文件不存在: {PARAM_FILE}")
        return None

    params = {}
    with open(PARAM_FILE, 'r') as f:
        for line in f:
            line = line.strip()

            # 跳过空行和注释
            if not line or line.startswith('#'):
                continue

            # 解析参数
            if '=' in line:
                key, value = line.split('=', 1)
                params[key.strip()] = value.strip()
            else:
                params[line.strip()] = None

    return params if params else None


def show_current_cmdline(ssh):
    """显示当前启动参数"""
    res = ssh.exec("cat /proc/cmdline")
    if res.rc == 0:
        print(f"\n📋 远程实验机当前启动参数:")
        print(f"   {res.stdout.strip()}")


def main():
    print("=" * 60)
    print("Boot参数注入工具 - 远程实验机")
    print("基于: grub_controller.py")
    print("=" * 60)

    # 创建SSH连接
    print("\n🔗 连接到远程实验机...")
    try:
        ssh = create_ssh()
        print("✅ 已连接")
    except Exception as e:
        print(f"❌ 连接失败: {e}")
        print("\n💡 请检查:")
        print("   1. 远程实验机是否开机")
        print("   2. 网络连接是否正常")
        print("   3. 配置文件: src/kernel_tuner/remote/remote_config.json")
        print("   4. SSH服务是否运行")
        return 1

    # 显示当前参数
    show_current_cmdline(ssh)

    # 读取参数
    print(f"\n📖 读取配置文件: {PARAM_FILE}")
    params = read_params()

    if not params:
        print("❌ 未找到要注入的参数")
        print(f"\n💡 请编辑 {PARAM_FILE} 文件，添加要注入的参数")
        print("   格式示例：")
        print("   mitigations=off")
        print("   audit=0")
        ssh.close()
        return 1

    print(f"✅ 读取到 {len(params)} 个参数:")
    for k, v in params.items():
        if v is None:
            print(f"   - {k}")
        else:
            print(f"   - {k}={v}")

    # 确认
    print("\n" + "=" * 60)
    response = input("确认注入这些参数到远程实验机? (y/N): ")
    if response.lower() != 'y':
        print("❌ 已取消")
        ssh.close()
        return 0

    print("\n" + "=" * 60)
    print("🚀 开始注入参数并测试")
    print("=" * 60)

    try:
        # 使用GrubController注入参数并重启
        print("\n📝 注入参数到远程实验机...")
        ctrl = GrubController(ssh)
        print("📝 调用 apply_via_grub_reboot...")

        ctrl.apply_via_grub_reboot(params)

        print("✅ 远程实验机已重启并恢复")

        # 验证参数是否生效
        print("\n📋 验证启动参数...")
        res = ssh.exec("cat /proc/cmdline")
        if res.rc == 0:
            print(f"   当前参数: {res.stdout.strip()}")

            # 检查参数是否生效
            all_applied = True
            for k, v in params.items():
                param = f"{k}={v}" if v else k
                if param in res.stdout:
                    print(f"   ✅ {param}")
                else:
                    print(f"   ❌ {param} (未生效)")
                    all_applied = False

            if not all_applied:
                print("\n⚠️  部分参数未生效，但仍继续测试...")

        # 运行Apache Bench测试
        print("\n" + "=" * 60)
        print("🚀 运行Apache Bench测试")
        print("=" * 60)

        benchmark = ApacheBenchmark(ssh)
        rps = benchmark.run()

        print("\n" + "=" * 60)
        print(f"✅ 测试完成！RPS: {rps:.2f}")
        print("=" * 60)

        ssh.close()
        return 0

    except Exception as e:
        print(f"\n❌ 发生错误: {e}")
        import traceback
        traceback.print_exc()
        ssh.close()
        return 1


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("\n\n❌ 用户中断")
        sys.exit(1)
