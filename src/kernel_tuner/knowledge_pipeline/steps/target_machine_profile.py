from __future__ import annotations

import json
import os
import re
import socket
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Optional

from ...remote.loadconfig import load_remote_config, resolve_remote_settings
from ...remote.ssh_manager import SSHManager


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _run_local(command: str) -> str:
    try:
        result = subprocess.run(
            command,
            shell=True,
            check=False,
            capture_output=True,
            text=True,
        )
        return (result.stdout or "").strip()
    except Exception:
        return ""


def _safe_int(raw: str, default: int = 0) -> int:
    try:
        return int(str(raw).strip())
    except Exception:
        return default


def _read_first_match(text: str, key: str) -> str:
    pattern = re.compile(rf"^{re.escape(key)}\s*:\s*(.+)$", re.IGNORECASE | re.MULTILINE)
    match = pattern.search(text or "")
    return match.group(1).strip() if match else ""


def _build_profile(
    source: str,
    host: str,
    machine: str,
    bits: int,
    kernel_system: str,
    kernel_release: str,
    kernel_version: str,
    cpu_vendor: str,
    cpu_model: str,
    logical_cpus: int,
    threads_per_core: int,
    sockets: int,
    numa_nodes: int,
    smt_control_available: bool,
    smt_active: Optional[bool],
    virtualization_flags: list[str],
    hypervisor_present: bool,
    sysfs_features: Dict[str, bool],
) -> Dict[str, Any]:
    machine_lower = (machine or "").lower()
    vendor_lower = (cpu_vendor or "").lower()

    return {
        "schema_version": 1,
        "collected_at": _utc_now_iso(),
        "source": source,
        "host": host,
        "kernel": {
            "system": kernel_system,
            "release": kernel_release,
            "version": kernel_version,
        },
        "arch": {
            "machine": machine,
            "bits": bits,
            "is_x86_64": machine_lower in {"x86_64", "amd64"},
            "is_arm64": machine_lower in {"aarch64", "arm64"},
        },
        "cpu": {
            "vendor": cpu_vendor,
            "model_name": cpu_model,
            "logical_cpus": logical_cpus,
            "threads_per_core": threads_per_core,
            "sockets": sockets,
            "virtualization_flags": virtualization_flags,
            "hypervisor_present": hypervisor_present,
            "is_intel": "intel" in vendor_lower,
            "is_amd": "amd" in vendor_lower,
        },
        "topology": {
            "numa_nodes": numa_nodes,
            "has_numa": numa_nodes > 1,
            "smt_control_available": smt_control_available,
            "smt_active": smt_active,
        },
        "sysfs_features": sysfs_features,
    }


class TargetMachineProfileCollector:
    """Collect target-machine profile and store it under data/inventory."""

    def __init__(self, project_root: Optional[Path] = None):
        if project_root is not None:
            self.project_root = Path(project_root)
        else:
            self.project_root = Path(__file__).resolve().parents[4]

    @property
    def default_inventory_path(self) -> Path:
        return self.project_root / "data" / "inventory" / "target_machine_profile.json"

    def _expected_remote_host(self) -> Optional[str]:
        try:
            cfg = load_remote_config()
            if not cfg:
                return None
            settings = resolve_remote_settings(cfg)
            return str(settings.host)
        except Exception:
            return None

    def _is_remote_profile_usable(self, profile: Dict[str, Any]) -> bool:
        if not isinstance(profile, dict):
            return False
        if str(profile.get("source", "")).lower() != "remote":
            return False

        expected_host = self._expected_remote_host()
        if not expected_host:
            return True

        actual_host = str(profile.get("host", "")).strip()
        return bool(actual_host) and actual_host == expected_host

    def load_profile(self, path: str | Path) -> Dict[str, Any]:
        profile_path = Path(path)
        if not profile_path.exists():
            return {}
        with open(profile_path, "r", encoding="utf-8") as f:
            return json.load(f)

    def save_profile(self, profile: Dict[str, Any], path: str | Path) -> Path:
        profile_path = Path(path)
        profile_path.parent.mkdir(parents=True, exist_ok=True)
        with open(profile_path, "w", encoding="utf-8") as f:
            json.dump(profile, f, indent=2, ensure_ascii=False)
        return profile_path

    def ensure_profile(
        self,
        path: str | Path | None = None,
        *,
        refresh: bool = False,
        prefer_remote: bool = True,
        require_remote: bool = True,
    ) -> Dict[str, Any]:
        profile_path = Path(path) if path else self.default_inventory_path
        if profile_path.exists() and not refresh:
            cached = self.load_profile(profile_path)
            if prefer_remote:
                if self._is_remote_profile_usable(cached):
                    return cached
                print("[Info] Cached target profile is not a valid remote profile; recollecting...")
            else:
                return cached

        profile = self.collect_profile(prefer_remote=prefer_remote, require_remote=require_remote)
        self.save_profile(profile, profile_path)
        return profile

    def collect_profile(self, *, prefer_remote: bool = True, require_remote: bool = True) -> Dict[str, Any]:
        if require_remote and not prefer_remote:
            raise ValueError("require_remote=True requires prefer_remote=True")

        if prefer_remote:
            remote_profile = self._collect_remote_profile()
            if remote_profile:
                return remote_profile
            if require_remote:
                raise RuntimeError("Failed to collect target machine profile from remote host")

        if require_remote:
            raise RuntimeError("Remote target profile is required, local fallback is disabled")
        return self._collect_local_profile()

    def _collect_local_profile(self) -> Dict[str, Any]:
        cpuinfo = _run_local("cat /proc/cpuinfo")
        lscpu = _run_local("lscpu")

        machine = _run_local("uname -m")
        bits = _safe_int(_run_local("getconf LONG_BIT"), default=64)
        kernel_system = _run_local("uname -s")
        kernel_release = _run_local("uname -r")
        kernel_version = _run_local("uname -v")
        host = socket.gethostname()

        cpu_vendor = _read_first_match(cpuinfo, "vendor_id") or _read_first_match(cpuinfo, "Hardware")
        cpu_model = _read_first_match(cpuinfo, "model name") or _read_first_match(cpuinfo, "Processor")
        logical_cpus = _safe_int(_run_local("nproc"), default=1)
        threads_per_core = _safe_int(_read_first_match(lscpu, "Thread(s) per core"), default=1)
        sockets = _safe_int(_read_first_match(lscpu, "Socket(s)"), default=1)

        numa_nodes = _safe_int(_read_first_match(lscpu, "NUMA node(s)"), default=1)
        if numa_nodes <= 0:
            numa_nodes = 1

        smt_control_available = os.path.exists("/sys/devices/system/cpu/smt/control")
        smt_active_raw = _run_local("cat /sys/devices/system/cpu/smt/active") if smt_control_available else ""
        smt_active = None
        if smt_control_available:
            smt_active = smt_active_raw.strip() == "1"

        flags = _read_first_match(cpuinfo, "flags") or _read_first_match(cpuinfo, "Features")
        virt_flags = [f for f in ["vmx", "svm"] if f in (flags or "").split()]
        hypervisor_present = "hypervisor" in (flags or "").split()

        sysfs_features = {
            "intel_pstate": os.path.exists("/sys/devices/system/cpu/intel_pstate"),
            "amd_pstate": os.path.exists("/sys/devices/system/cpu/amd_pstate"),
            "smt_control": smt_control_available,
            "numa_node_root": os.path.exists("/sys/devices/system/node"),
        }

        return _build_profile(
            source="local",
            host=host,
            machine=machine,
            bits=bits,
            kernel_system=kernel_system,
            kernel_release=kernel_release,
            kernel_version=kernel_version,
            cpu_vendor=cpu_vendor,
            cpu_model=cpu_model,
            logical_cpus=logical_cpus,
            threads_per_core=threads_per_core,
            sockets=sockets,
            numa_nodes=numa_nodes,
            smt_control_available=smt_control_available,
            smt_active=smt_active,
            virtualization_flags=virt_flags,
            hypervisor_present=hypervisor_present,
            sysfs_features=sysfs_features,
        )

    def _collect_remote_profile(self) -> Dict[str, Any]:
        try:
            cfg = load_remote_config()
            if not cfg:
                return {}
            settings = resolve_remote_settings(cfg)

            ssh = SSHManager(
                host=settings.host,
                port=settings.port,
                username=settings.username,
                password=settings.password,
                key_filename=settings.key_filename,
                connect_timeout=settings.connect_timeout,
            )
            ssh.connect()
            try:
                def rexec(cmd: str) -> str:
                    result = ssh.exec(cmd)
                    return (result.stdout or "").strip()

                cpuinfo = rexec("cat /proc/cpuinfo")
                lscpu = rexec("lscpu")

                machine = rexec("uname -m")
                bits = _safe_int(rexec("getconf LONG_BIT"), default=64)
                kernel_system = rexec("uname -s")
                kernel_release = rexec("uname -r")
                kernel_version = rexec("uname -v")
                host = settings.host

                cpu_vendor = _read_first_match(cpuinfo, "vendor_id") or _read_first_match(cpuinfo, "Hardware")
                cpu_model = _read_first_match(cpuinfo, "model name") or _read_first_match(cpuinfo, "Processor")
                logical_cpus = _safe_int(rexec("nproc"), default=1)
                threads_per_core = _safe_int(_read_first_match(lscpu, "Thread(s) per core"), default=1)
                sockets = _safe_int(_read_first_match(lscpu, "Socket(s)"), default=1)

                numa_nodes = _safe_int(_read_first_match(lscpu, "NUMA node(s)"), default=1)
                if numa_nodes <= 0:
                    numa_nodes = 1

                smt_control_available = rexec("test -e /sys/devices/system/cpu/smt/control && echo 1 || echo 0") == "1"
                smt_active = None
                if smt_control_available:
                    smt_active = rexec("cat /sys/devices/system/cpu/smt/active") == "1"

                flags = _read_first_match(cpuinfo, "flags") or _read_first_match(cpuinfo, "Features")
                virt_flags = [f for f in ["vmx", "svm"] if f in (flags or "").split()]
                hypervisor_present = "hypervisor" in (flags or "").split()

                sysfs_features = {
                    "intel_pstate": rexec("test -e /sys/devices/system/cpu/intel_pstate && echo 1 || echo 0") == "1",
                    "amd_pstate": rexec("test -e /sys/devices/system/cpu/amd_pstate && echo 1 || echo 0") == "1",
                    "smt_control": smt_control_available,
                    "numa_node_root": rexec("test -e /sys/devices/system/node && echo 1 || echo 0") == "1",
                }

                return _build_profile(
                    source="remote",
                    host=host,
                    machine=machine,
                    bits=bits,
                    kernel_system=kernel_system,
                    kernel_release=kernel_release,
                    kernel_version=kernel_version,
                    cpu_vendor=cpu_vendor,
                    cpu_model=cpu_model,
                    logical_cpus=logical_cpus,
                    threads_per_core=threads_per_core,
                    sockets=sockets,
                    numa_nodes=numa_nodes,
                    smt_control_available=smt_control_available,
                    smt_active=smt_active,
                    virtualization_flags=virt_flags,
                    hypervisor_present=hypervisor_present,
                    sysfs_features=sysfs_features,
                )
            finally:
                ssh.close()
        except Exception as e:
            print(f"[Warn] Remote machine profile collection failed: {e}")
            return {}
