#!/usr/bin/env python3
"""
基于grub_controller.py的本地Boot参数测试工具
复用现有代码逻辑，用于测试mitigations=off参数的性能影响

使用方法:
    python test_mitigations_off.py
"""

import sys
import os
import time
import subprocess
import re
from pathlib import Path

# 添加src目录到Python路径
sys.path.insert(0, str(Path(__file__).parent.parent.parent / "src"))

from kernel_tuner.core.evaluation.benchmark import ApacheBenchmark
from kernel_tuner.remote.ssh_manager import SSHManager


class LocalExecutor:
    """本地命令执行器，模拟SSHManager接口"""

    def __init__(self):
        pass

    def exec(self, command: str, sudo: bool = False) -> object:
        """执行本地命令"""
        if sudo:
            command = f"sudo {command}"

        print(f"[CMD] {command}")

        result = subprocess.run(
            command,
            shell=True,
            capture_output=True,
            text=True
        )

        # 返回类似ExecResult的对象
        class ExecResult:
            def __init__(self, rc, stdout):
                self.rc = rc
                self.stdout = stdout

        return ExecResult(result.returncode, result.stdout)


class LocalGrubController:
    """
    本地GRUB控制器
    基于kernel_tuner/actuators/grub_controller.py的逻辑
    适配本地执行环境
    """

    def __init__(self):
        self.executor = LocalExecutor()

    def _get_base_cmdline(self) -> str:
        """提取当前运行的内核基础参数"""
        res = self.executor.exec("cat /proc/cmdline")
        if res.rc != 0:
            raise RuntimeError("Failed to read /proc/cmdline")

        current_args = res.stdout.strip().split()
        keep_args = []

        for arg in current_args:
            # 保留root设备、读写权限等关键参数
            if arg.startswith("root=") or arg == "ro" or arg == "rw":
                keep_args.append(arg)
            # 保留console设置
            if arg.startswith("console="):
                keep_args.append(arg)

        return " ".join(keep_args)

    def get_current_cmdline(self) -> str:
        """获取当前启动参数"""
        res = self.executor.exec("cat /proc/cmdline")
        if res.rc == 0:
            return res.stdout.strip()
        return ""

    def check_param_exists(self, param: str) -> bool:
        """检查参数是否已存在"""
        cmdline = self.get_current_cmdline()
        return param in cmdline

    def backup_grub(self) -> bool:
        """备份GRUB配置"""
        print("[GRUB] 备份GRUB配置...")

        res = self.executor.exec("cp /etc/default/grub /etc/default/grub.backup", sudo=True)
        if res.rc == 0:
            print("[GRUB] ✓ 已备份到 /etc/default/grub.backup")
            return True
        else:
            print(f"[GRUB] ✗ 备份失败: {res.stdout}")
            return False

    def restore_grub(self) -> bool:
        """恢复GRUB配置"""
        print("[GRUB] 恢复GRUB配置...")

        res = self.executor.exec("cp /etc/default/grub.backup /etc/default/grub", sudo=True)
        if res.rc != 0:
            print(f"[GRUB] ✗ 恢复失败: {res.stdout}")
            return False

        # 更新GRUB
        return self.update_grub()

    def inject_boot_params(self, params: dict) -> bool:
        """
        注入boot参数到GRUB配置

        Args:
            params: 参数字典，例如 {"mitigations": "off"}
        """
        print(f"[GRUB] 注入Boot参数: {params}")

        # 构建参数字符串
        param_parts = []
        for k, v in params.items():
            if v is None or v == "":
                param_parts.append(k)
            else:
                param_parts.append(f"{k}={v}")

        param_str = " ".join(param_parts)

        # 读取当前GRUB配置
        res = self.executor.exec("cat /etc/default/grub")
        if res.rc != 0:
            print(f"[GRUB] ✗ 读取GRUB配置失败: {res.stdout}")
            return False

        current_content = res.stdout

        # 查找GRUB_CMDLINE_LINUX_DEFAULT行
        pattern = r'GRUB_CMDLINE_LINUX_DEFAULT="([^"]*)"'
        match = re.search(pattern, current_content)

        if not match:
            print("[GRUB] ✗ 未找到GRUB_CMDLINE_LINUX_DEFAULT行")
            return False

        current_params = match.group(1)
        print(f"[GRUB] 当前参数: {current_params}")

        # 检查参数是否已存在
        if param_str in current_params:
            print(f"[GRUB] ⚠ 参数 '{param_str}' 已存在")
            return True

        # 添加新参数
        new_params = f'{current_params} {param_str}'.strip()
        new_content = re.sub(
            pattern,
            f'GRUB_CMDLINE_LINUX_DEFAULT="{new_params}"',
            current_content
        )

        print(f"[GRUB] 新参数: {new_params}")

        # 写入新配置（使用tee避免权限问题）
        escaped_content = new_content.replace("'", "'\\''")
        cmd = f"echo '{escaped_content}' | sudo tee /etc/default/grub > /dev/null"
        res = self.executor.exec(cmd)

        if res.rc != 0:
            print(f"[GRUB] ✗ 写入GRUB配置失败: {res.stdout}")
            return False

        print("[GRUB] ✓ 已更新GRUB配置文件")
        return True

    def update_grub(self) -> bool:
        """更新GRUB配置"""
        print("[GRUB] 更新GRUB (update-grub)...")

        res = self.executor.exec("update-grub", sudo=True)
        if res.rc == 0:
            print("[GRUB] ✓ GRUB配置已更新")
            return True
        else:
            print(f"[GRUB] ✗ 更新失败: {res.stdout}")
            return False

    def reboot_system(self, timeout: int = 300) -> bool:
        """重启系统并等待恢复"""
        print("[GRUB] 重启系统...")

        # 询问确认
        response = input("       系统即将重启，请确认? [y/N]: ")
        if response.lower() != 'y':
            print("[GRUB] 已取消重启")
            return False

        print("       系统将在5秒后重启...")
        time.sleep(5)

        # 执行重启
        self.executor.exec("reboot", sudo=True)

        # 等待系统恢复
        print("[GRUB] 等待系统恢复...")
        time.sleep(30)  # 初始等待

        start_time = time.time()

        while time.time() - start_time < timeout:
            time.sleep(10)
            res = self.executor.exec("echo 'alive'")
            if res.rc == 0:
                elapsed = time.time() - start_time
                print(f"[GRUB] ✓ 系统已恢复 (耗时 {elapsed:.1f}秒)")
                return True

        print("[GRUB] ✗ 系统恢复超时")
        return False


class LocalApacheBenchmark:
    """
    本地Apache Bench测试器
    基于kernel_tuner/core/evaluation/benchmark.py的逻辑
    """

    def __init__(self):
        pass

    def run(self, warmup: bool = True) -> float:
        """运行Apache Bench测试"""
        print("[Benchmark] 检查ab命令...")

        # 检查ab是否已安装
        res = subprocess.run(
            "which ab",
            shell=True,
            capture_output=True,
            text=True
        )

        if res.returncode != 0:
            print("[Benchmark] ✗ 未找到ab命令")
            print("            请安装apache2-utils:")
            print("              Ubuntu/Debian: sudo apt-get install apache2-utils")
            print("              CentOS/RHEL: sudo yum install httpd-tools")
            return 0.0

        # 预热
        if warmup:
            print("[Benchmark] 预热中...")
            subprocess.run(
                "ab -n 1000 -c 10 http://localhost/",
                shell=True,
                capture_output=True
            )

        # 正式测试
        cmd = "ab -n 100000 -c 50 -k http://localhost/"
        print(f"[Benchmark] 运行测试: {cmd}")
        print("[Benchmark] (这可能需要几分钟...)")

        res = subprocess.run(
            cmd,
            shell=True,
            capture_output=True,
            text=True
        )

        if res.returncode != 0:
            print(f"[Benchmark] ✗ 测试失败: {res.stderr}")
            return 0.0

        # 解析结果
        match = re.search(r"Requests per second:\s+([\d\.]+)", res.stdout)
        if match:
            rps = float(match.group(1))
            print(f"\n{'='*60}")
            print(f"[Benchmark] 结果: {rps:.2f} RPS (Requests Per Second)")
            print(f"{'='*60}\n")
            return rps
        else:
            print("[Benchmark] ✗ 无法解析结果")
            print(f"输出:\n{res.stdout}")
            return 0.0


class BootParamTester:
    """Boot参数测试器主类"""

    def __init__(self):
        self.grub = LocalGrubController()
        self.benchmark = LocalApacheBenchmark()
        self.test_results = []

    def show_current_status(self):
        """显示当前状态"""
        print(f"\n{'='*60}")
        print("当前系统状态")
        print(f"{'='*60}")

        cmdline = self.grub.get_current_cmdline()
        print(f"\n启动参数:")
        print(f"  {cmdline}")

        # 检查mitigations参数
        if "mitigations=off" in cmdline:
            print(f"\n  ✓ mitigations=off 已启用")
        else:
            print(f"\n  ✗ mitigations=off 未启用")

    def inject_test_params(self):
        """注入测试参数"""
        print(f"\n{'='*60}")
        print("注入Boot参数")
        print(f"{'='*60}\n")

        # 备份
        if not self.grub.backup_grub():
            return False

        # 注入参数
        test_params = {
            "mitigations": "off",
        }

        if not self.grub.inject_boot_params(test_params):
            print("\n[ERROR] 注入失败，正在恢复...")
            self.grub.restore_grub()
            return False

        # 更新GRUB
        if not self.grub.update_grub():
            print("\n[ERROR] 更新失败，正在恢复...")
            self.grub.restore_grub()
            return False

        print("\n✓ 参数注入完成！")
        print("  请重启系统使参数生效")
        return True

    def verify_params(self):
        """验证参数是否生效"""
        print(f"\n{'='*60}")
        print("验证参数")
        print(f"{'='*60}\n")

        cmdline = self.grub.get_current_cmdline()
        expected_params = {
            "mitigations": "off"
        }

        all_ok = True
        for key, value in expected_params.items():
            param = f"{key}={value}" if value else key
            if param in cmdline:
                print(f"  ✓ {param}")
            else:
                print(f"  ✗ {param} (未生效)")
                all_ok = False

        if all_ok:
            print("\n✓ 所有参数已生效")
        else:
            print("\n✗ 部分参数未生效，请检查")

        return all_ok

    def run_benchmark(self):
        """运行性能测试"""
        print(f"\n{'='*60}")
        print("运行Apache Bench测试")
        print(f"{'='*60}\n")

        rps = self.benchmark.run(warmup=True)

        # 保存结果
        self.test_results.append({
            "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
            "rps": rps,
            "cmdline": self.grub.get_current_cmdline()
        })

        return rps

    def compare_performance(self):
        """对比测试"""
        print(f"\n{'='*60}")
        print("性能对比测试")
        print(f"{'='*60}\n")

        # 测试当前配置
        print("[测试1] 当前配置")
        rps1 = self.run_benchmark()

        # 询问是否测试mitigations=off
        response = input("\n是否测试 mitigations=off 配置? [y/N]: ")
        if response.lower() == 'y':
            # 检查参数是否已生效
            if self.grub.check_param_exists("mitigations=off"):
                print("\n[测试2] mitigations=off 配置")
                rps2 = self.run_benchmark()

                # 计算性能提升
                if rps1 > 0 and rps2 > 0:
                    improvement = ((rps2 - rps1) / rps1) * 100
                    print(f"\n{'='*60}")
                    print("性能对比结果:")
                    print(f"  当前配置: {rps1:.2f} RPS")
                    print(f"  mitigations=off: {rps2:.2f} RPS")
                    print(f"  性能提升: {improvement:+.2f}%")
                    print(f"{'='*60}\n")
            else:
                print("\n⚠ mitigations=off 未生效")
                print("  请先重启系统或注入参数")

    def show_summary(self):
        """显示测试汇总"""
        if not self.test_results:
            print("\n没有测试结果")
            return

        print(f"\n{'='*60}")
        print("测试结果汇总")
        print(f"{'='*60}")

        for i, result in enumerate(self.test_results, 1):
            print(f"\n测试 #{i}:")
            print(f"  时间: {result['timestamp']}")
            print(f"  RPS: {result['rps']:.2f}")
            cmdline_short = result['cmdline'][:80] + "..." if len(result['cmdline']) > 80 else result['cmdline']
            print(f"  启动参数: {cmdline_short}")

    def interactive_menu(self):
        """交互式菜单"""
        while True:
            print(f"\n{'='*60}")
            print("Boot参数测试工具 - mitigations=off")
            print(f"{'='*60}")
            print("1) 查看当前状态")
            print("2) 注入 mitigations=off 参数")
            print("3) 验证参数是否生效")
            print("4) 运行Apache Bench测试")
            print("5) 性能对比测试")
            print("6) 恢复原始GRUB配置")
            print("7) 重启系统")
            print("0) 退出")
            print(f"{'='*60}")

            choice = input("\n请选择 [0-7]: ").strip()

            if choice == "1":
                self.show_current_status()
            elif choice == "2":
                self.inject_test_params()
            elif choice == "3":
                self.verify_params()
            elif choice == "4":
                self.run_benchmark()
            elif choice == "5":
                self.compare_performance()
            elif choice == "6":
                self.grub.restore_grub()
            elif choice == "7":
                self.grub.reboot_system()
            elif choice == "0":
                print("\n退出")
                break
            else:
                print("\n无效选择")

            print()


def main():
    """主函数"""
    print("="*60)
    print("Boot参数测试工具")
    print("基于: kernel_tuner/actuators/grub_controller.py")
    print("="*60)

    tester = BootParamTester()
    tester.interactive_menu()


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\n\n用户中断")
    except Exception as e:
        print(f"\n发生错误: {e}")
        import traceback
        traceback.print_exc()
