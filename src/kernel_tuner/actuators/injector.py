import time
from typing import Dict, Any, Optional
from ..core.abstractions import BaseInjector
from ..remote.ssh_manager import SSHManager


class LinuxInjector(BaseInjector):
    """
    Generic Linux Injector implementing common functionality.
    """

    def __init__(self, ssh_manager: SSHManager):
        self.ssh = ssh_manager

    def connect(self) -> bool:
        try:
            self.ssh.connect()
            return True
        except Exception as e:
            print(f"Connection failed: {e}")
            return False

    def disconnect(self):
        self.ssh.client.close()

    def check_alive(self) -> bool:
        try:
            res = self.ssh.exec("echo 'alive'")
            return res.rc == 0
        except:
            return False

    def get_system_info(self) -> Dict[str, str]:
        info = {}
        res = self.ssh.exec("cat /etc/os-release")
        if res.rc == 0:
            for line in res.stdout.splitlines():
                if "=" in line:
                    k, v = line.split("=", 1)
                    info[k.strip()] = v.strip().strip('"')

        res = self.ssh.exec("uname -r")
        if res.rc == 0:
            info["KERNEL_VERSION"] = res.stdout.strip()

        return info

    def apply_sysctl_params(self, params: Dict[str, Any]) -> bool:
        """
        Apply sysctl parameters using 'sysctl -w'.
        """
        success = True
        for key, value in params.items():
            cmd = f"sudo sysctl -w {key}={value}"
            res = self.ssh.exec(cmd)
            if res.rc != 0:
                print(f"Failed to set sysctl {key}={value}: {res.stdout}")
                success = False
        return success

    def apply_sysfs_params(self, params: Dict[str, Any]) -> bool:
        """
        Apply sysfs parameters by writing to files.
        Input key should be the path relative to /sys/ or full path.
        Example: {'/sys/kernel/mm/transparent_hugepage/enabled': 'always'}
        or {'kernel/mm/transparent_hugepage/enabled': 'always'}
        """
        success = True
        for key, value in params.items():
            # Normalize path: ensure it starts with /sys/ if not absolute
            path = key
            if not path.startswith("/"):
                path = f"/sys/{path}"

            cmd = f"echo '{value}' | sudo tee {path}"
            res = self.ssh.exec(cmd)
            if res.rc != 0:
                print(f"Failed to set sysfs {path}={value}: {res.stdout}")
                success = False
        return success

    def reboot_and_wait(self, timeout: int = 300) -> bool:
        print("Rebooting target...")
        self.ssh.exec("sudo reboot")
        self.disconnect()

        start_time = time.time()
        time.sleep(10)  # Wait for shutdown

        while time.time() - start_time < timeout:
            try:
                # instantiate a new connection check
                # Note: SSHManager.connect usually blocks or fails fast.
                # We need a robust retry loop here or rely on connect's timeout.
                self.connect()
                if self.check_alive():
                    print("Target is back online.")
                    return True
            except:
                pass
            time.sleep(5)

        print("Reboot timed out.")
        return False

    def _update_grub_file(self, params: Dict[str, Any]):
        """
        Helper to construct GRUB_CMDLINE_LINUX_DEFAULT string and update /etc/default/grub.
        This is a simplistic implementation that overwrites the variable.
        """
        # 1. Read current content
        # For simplicity in this demo, we assume we append/replace specific keys.
        # But robust grub handling is complex.
        # A better approach is often to use `grubby` if available.
        # Here we will try to append to GRUB_CMDLINE_LINUX and let the OS handle it,
        # or we construct a full string.

        # Let's construct a parameter string
        param_str = " ".join([f"{k}={v}" for k, v in params.items()])

        # We will append these to GRUB_CMDLINE_LINUX_DEFAULT
        # Caution: multiple runs will append repeatedly if we don't clean up.
        # A production version should Parse -> Modify -> Write.

        # For this skeleton, we will use a marker to replace our managed params.
        # But implementing a full Grub parser is out of scope for a snippet.
        # We will assume we are adding to the end for now.

        # SAFE OPTION: Use a file in /etc/default/grub.d/ if supported (Ubuntu)
        # But Fedora uses /etc/sysconfig/grub usually linked to /etc/default/grub.

        pass


class UbuntuInjector(LinuxInjector):
    def apply_boot_params(self, params: Dict[str, Any]) -> bool:
        # Ubuntu specific implementation
        # Strategy: Create/Update /etc/default/grub.d/99-tuner.cfg
        # This is safer than editing /etc/default/grub directly.

        param_str = " ".join([f"{k}={v}" for k, v in params.items()])
        content = (
            f'GRUB_CMDLINE_LINUX_DEFAULT="$GRUB_CMDLINE_LINUX_DEFAULT {param_str}"'
        )

        cmd = f"echo '{content}' | sudo tee /etc/default/grub.d/99-tuner.cfg"
        res = self.ssh.exec(cmd)
        if res.rc != 0:
            print(f"Failed to write grub config: {res.stdout}")
            return False

        # Update grub
        res = self.ssh.exec("sudo update-grub")
        if res.rc != 0:
            print(f"Failed to update-grub: {res.stdout}")
            return False

        return True


class FedoraInjector(LinuxInjector):
    def apply_boot_params(self, params: Dict[str, Any]) -> bool:
        # Fedora implementation using grubby is preferred, but let's stick to grub.cfg gen for now
        # to match the user's "update grub" mental model.
        # Fedora doesn't have /etc/default/grub.d/ by default on all versions.
        # We might need to edit /etc/default/grub.

        param_str = " ".join([f"{k}={v}" for k, v in params.items()])

        # Backup first
        self.ssh.exec("sudo cp /etc/default/grub /etc/default/grub.bak")

        # We need to be careful not to duplicate params.
        # For this prototype, we will just Append to the line starting with GRUB_CMDLINE_LINUX.
        # This is risky for repeated runs.
        # Better: Use grubby.
        # grubby --update-kernel=ALL --args="key=value"

        try:
            # Check if grubby exists
            if self.ssh.exec("which grubby").rc == 0:
                args = " ".join([f"{k}={v}" for k, v in params.items()])
                cmd = f"sudo grubby --update-kernel=ALL --args='{args}'"
                res = self.ssh.exec(cmd)
                return res.rc == 0
            else:
                # Fallback to grub2-mkconfig
                # This is hard to do safely without parsing.
                print(
                    "grubby not found on Fedora, unsafe to proceed with raw sed editing."
                )
                return False
        except Exception as e:
            print(f"Fedora update failed: {e}")
            return False
