import sys
from pathlib import Path

# Adjust imports based on project structure
project_root = Path(__file__).resolve().parents[3]
sys.path.append(str(project_root))

try:
    from tools.remote.ssh_manager import SSHManager
except ImportError:
    pass

class RuntimeController:
    """
    负责在远程机器上实时修改运行时参数 (Sysctl & Sysfs)。
    包含自动备份和回滚机制，防止配置导致系统不稳定。
    """
    def __init__(self, ssh_client: SSHManager):
        self.ssh = ssh_client
        # 存储原始值用于回滚: { "param_name": ("type", "original_value") }
        # type 为 "sysctl" 或 "sysfs"
        self.backup_values = {}

    def apply_config(self, config: dict):
        """
        应用参数配置字典。
        :param config: 字典 { "net.ipv4.tcp_rmem": "...", "/sys/block/sda/...": "..." }
        """
        print(f"[RuntimeActuator] Applying {len(config)} parameters...")
        
        for name, value in config.items():
            # 1. Sysfs Path (以 / 开头)
            if name.startswith('/'):
               self._apply_sysfs(name, value)
            # 2. Sysctl Key (包含且不以 / 开头)
            elif '.' in name or 'kernel' in name or 'vm' in name or 'net' in name:
               self._apply_sysctl(name, value)
            else:
               print(f"[RuntimeActuator] Warning: Unknown parameter format '{name}', skipping.")

    def _read_sysfs(self, path: str) -> str:
        """读取 Sysfs 文件内容"""
        # 使用 cat 读取
        res = self.ssh.exec(f"cat {path}")
        if res.rc == 0:
            return res.stdout.strip()
        return None

    def _read_sysctl(self, key: str) -> str:
        """读取 Sysctl 参数值"""
        # 使用 sysctl -n 读取
        res = self.ssh.exec(f"sysctl -n {key}")
        if res.rc == 0:
            return res.stdout.strip()
        return None

    def _apply_sysfs(self, path: str, value):
        """应用 Sysfs 参数"""
        # 0. 备份 (如果尚未备份)
        if path not in self.backup_values:
            original = self._read_sysfs(path)
            if original is not None:
                self.backup_values[path] = ("sysfs", original)
            else:
                # 如果读不到，可能文件不存在或权限问题，不再尝试写入
                print(f"[RuntimeActuator] Warning: Cannot read original value for {path}, skipping write.")
                return

        # 1. 构造写入命令
        # echo 'value' | sudo tee path
        # 使用 tee 可以较好地处理 sudo 权限重定向问题
        # 加上 quotes 防止值中包含空格导致错误
        cmd = f"echo '{value}' | sudo tee {path} > /dev/null"
        
        # 2. 执行
        res = self.ssh.exec(cmd, sudo=True)
        if res.rc != 0:
            print(f"[RuntimeActuator] Failed to write '{value}' to {path}: {res.stderr.strip()}")

    def _apply_sysctl(self, key: str, value):
        """应用 Sysctl 参数"""
        # 0. 备份
        if key not in self.backup_values:
            original = self._read_sysctl(key)
            if original is not None:
                self.backup_values[key] = ("sysctl", original)
            else:
                print(f"[RuntimeActuator] Warning: Cannot read original value for {key}, skipping write.")
                return

        # 1. 构造命令
        # sudo sysctl -w key='value'
        cmd = f"sudo sysctl -w {key}='{value}'"
        
        # 2. 执行
        res = self.ssh.exec(cmd, sudo=True)
        if res.rc != 0:
            # sysctl 有时会报错但不一定完全失败，或者参数不可写
            print(f"[RuntimeActuator] Failed to set sysctl {key}: {res.stderr.strip()}")

    def rollback(self):
        """将所有已修改的参数恢复到原始值"""
        if not self.backup_values:
            return

        print(f"[RuntimeActuator] Rolling back {len(self.backup_values)} parameters...")
        for name, (type_, val) in self.backup_values.items():
            if type_ == "sysfs":
                # 恢复 sysfs
                cmd = f"echo '{val}' | sudo tee {name} > /dev/null"
                self.ssh.exec(cmd, sudo=True)
            elif type_ == "sysctl":
                # 恢复 sysctl
                cmd = f"sudo sysctl -w {name}='{val}'"
                self.ssh.exec(cmd, sudo=True)
        
        self.backup_values.clear()
        print("[RuntimeActuator] Rollback complete.")
