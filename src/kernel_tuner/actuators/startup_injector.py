from __future__ import annotations

import shlex
import time
from typing import Any, Dict, List, Tuple

from ..remote.ssh_manager import SSHManager
from .grub_controller import GrubController


class StartupRuntimeInjector:
    """Apply startup (boot) and runtime (sysctl/sysfs) parameters on target host."""

    def __init__(self, ssh_client: SSHManager, stabilization_sec: int = 10):
        self.ssh = ssh_client
        self.stabilization_sec = max(0, int(stabilization_sec))

    def apply_boot_params_and_wait(
        self,
        params: Dict[str, Any],
    ) -> None:
        """Inject boot params via GRUB one-shot reboot and wait for system stabilization."""
        if not params:
            return

        controller = GrubController(self.ssh)
        controller.apply_via_grub_reboot(params)
        if self.stabilization_sec > 0:
            print(f"[Injector] waiting {self.stabilization_sec}s for post-boot stabilization...")
            time.sleep(self.stabilization_sec)

    def apply_sysctl_params(self, params: Dict[str, Any]) -> List[Tuple[str, str]]:
        errors: List[Tuple[str, str]] = []
        for key, value in params.items():
            safe_key = str(key).strip()
            if not safe_key:
                continue
            safe_value = shlex.quote(str(value))
            cmd = f"sysctl -w {safe_key}={safe_value}"
            res = self.ssh.exec(cmd, sudo=True)
            if res.rc != 0:
                errors.append((safe_key, res.stdout.strip()))
        return errors

    def apply_sysfs_params(self, params: Dict[str, Any]) -> List[Tuple[str, str]]:
        errors: List[Tuple[str, str]] = []
        for raw_path, value in params.items():
            path = str(raw_path).strip()
            if not path:
                continue
            if not path.startswith("/"):
                path = f"/sys/{path.lstrip('/')}"

            exists_res = self.ssh.exec(f"test -e {shlex.quote(path)}")
            if exists_res.rc != 0:
                errors.append((path, "sysfs_path_not_found"))
                continue

            writable_res = self.ssh.exec(f"test -w {shlex.quote(path)}", sudo=True)
            if writable_res.rc != 0:
                errors.append((path, "sysfs_path_not_writable"))
                continue

            normalized_value: Any = value
            if path.endswith("/demote_size"):
                text = str(value).strip()
                if text and text[-2:].lower() != "kb":
                    if text.isdigit():
                        normalized_value = f"{text}kB"

            # Many sysfs nodes accept newline-terminated payloads more reliably.
            safe_value = shlex.quote(str(normalized_value))
            safe_path = shlex.quote(path)
            cmd = f"sh -lc \"echo {safe_value} > {safe_path}\""
            res = self.ssh.exec(cmd, sudo=True)
            if res.rc != 0:
                current = self.ssh.exec(f"cat {safe_path}", sudo=True)
                current_val = current.stdout.strip() if current.rc == 0 else "<unreadable>"
                errors.append((path, f"write_failed: {res.stdout.strip()} | current={current_val}"))
                continue
        return errors

    def apply_runtime_params(
        self,
        *,
        sysctl_params: Dict[str, Any],
        sysfs_params: Dict[str, Any],
    ) -> List[Tuple[str, str]]:
        errors: List[Tuple[str, str]] = []
        errors.extend(self.apply_sysctl_params(sysctl_params))
        errors.extend(self.apply_sysfs_params(sysfs_params))
        return errors
