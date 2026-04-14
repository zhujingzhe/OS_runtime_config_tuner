import json
import math
import re
import time
from statistics import mean, stdev
from typing import Dict, Iterable, Optional, Set

from ...remote.loadconfig import load_remote_config, resolve_remote_settings
from ...remote.ssh_manager import SSHManager


class OSSystemCapabilities:
    def __init__(self, duration_per_test: int = 5):
        self.duration = duration_per_test
        self.json_out = "/tmp/os_observer_metrics.json"

        cfg = load_remote_config()
        settings = resolve_remote_settings(cfg)
        self.ssh = SSHManager(
            host=settings.host,
            port=settings.port,
            username=settings.username,
            password=settings.password,
            key_filename=settings.key_filename,
        )
        self.ssh.connect()

        result = self.ssh.exec("nproc")
        self.cores = int(result.stdout.strip())

    def close(self):
        self.ssh.close()

    @staticmethod
    def _t_critical_95(n: int) -> float:
        if n <= 1:
            return 0.0
        dof = n - 1
        t_table = {
            1: 12.706,
            2: 4.303,
            3: 3.182,
            4: 2.776,
            5: 2.571,
            6: 2.447,
            7: 2.365,
            8: 2.306,
            9: 2.262,
            10: 2.228,
            11: 2.201,
            12: 2.179,
            13: 2.160,
            14: 2.145,
            15: 2.131,
            16: 2.120,
            17: 2.110,
            18: 2.101,
            19: 2.093,
            20: 2.086,
            21: 2.080,
            22: 2.074,
            23: 2.069,
            24: 2.064,
            25: 2.060,
            26: 2.056,
            27: 2.052,
            28: 2.048,
            29: 2.045,
            30: 2.042,
        }
        return t_table.get(dof, 1.96)

    @staticmethod
    def _compute_stats(values):
        clean_values = [float(v) for v in values if v is not None]
        n = len(clean_values)
        if n == 0:
            return {
                "n": 0,
                "mean": None,
                "std": None,
                "ci95_lower": None,
                "ci95_upper": None,
                "ci95_half_width": None,
                "confidence": 0.0,
            }

        mu = mean(clean_values)
        if n == 1:
            sd = 0.0
            half_width = 0.0
        else:
            sd = stdev(clean_values)
            t_crit = OSSystemCapabilities._t_critical_95(n)
            half_width = t_crit * (sd / math.sqrt(n))

        if abs(mu) > 1e-12:
            relative_half_width = abs(half_width / mu)
            confidence = max(0.0, min(1.0, 1.0 - relative_half_width))
        else:
            confidence = 1.0 if half_width == 0 else 0.0

        return {
            "n": n,
            "mean": mu,
            "std": sd,
            "ci95_lower": mu - half_width,
            "ci95_upper": mu + half_width,
            "ci95_half_width": half_width,
            "confidence": confidence,
        }

    @staticmethod
    def _all_metric_names() -> Set[str]:
        return {
            "syscall_ops_sec",
            "ctx_switch_ops_sec",
            "page_fault_ops_sec",
            "mmap_ops_sec",
            "sched_contention_sec",
            "tcp_loopback_p99_usec",
            "vfs_shm_p99_ns",
        }

    def _normalize_selected_metrics(
        self,
        selected_metrics: Optional[Iterable[str]],
    ) -> Set[str]:
        valid = self._all_metric_names()
        if not selected_metrics:
            return valid

        picked = {str(metric).strip() for metric in selected_metrics if str(metric).strip()}
        unknown = picked - valid
        if unknown:
            print(f"[Warning] Unknown metrics ignored: {sorted(unknown)}")
        normalized = picked & valid
        if not normalized:
            raise ValueError("No valid metrics selected. Please choose from supported metric names.")
        return normalized

    def _run_stress_ng(self, stressors: str):
        results = {}
        cmd = f"stress-ng {stressors} --timeout {self.duration}s --metrics-brief --json {self.json_out}"
        result = self.ssh.exec(cmd)

        used_json = True
        if result.rc != 0 and "unrecognized option '--json'" in result.stdout:
            used_json = False
            cmd = f"stress-ng {stressors} --timeout {self.duration}s --metrics-brief"
            result = self.ssh.exec(cmd)

        if result.rc != 0:
            print(f"[Warning] stress-ng failed with code {result.rc}: {result.stdout}")
            return results

        if used_json:
            json_res = self.ssh.exec(f"cat {self.json_out}")
            try:
                data = json.loads(json_res.stdout)
                for metric in data.get("metrics", []):
                    val = metric.get("bogo-ops-per-second-usr-sys-time", metric.get("bogo-ops"))
                    results[metric["stressor"]] = float(val)
            except Exception as e:
                print(f"[Warning] Failed to parse stress-ng JSON: {e}")
        else:
            for line in result.stdout.splitlines():
                line = line.strip()
                if not line:
                    continue
                if "info:" in line:
                    parts = line.split("info:")[1].strip().split()
                    if len(parts) > 3:
                        stressor_name = parts[1]
                        try:
                            val = float(parts[-1]) if len(parts) >= 8 else float(parts[2])
                            results[stressor_name] = val
                        except ValueError:
                            pass
        return results

    def measure_syscall_and_switch(self):
        stressor_candidates = ["getpid", "syscall", "cpu"]
        for sys_stressor in stressor_candidates:
            stressors = f"--{sys_stressor} 1 --switch {self.cores}"
            res = self._run_stress_ng(stressors)
            if res and sys_stressor in res:
                res["getpid"] = res[sys_stressor]
                return res
        return {}

    def measure_memory_management(self):
        stressors = f"--fault {self.cores} --mmap {self.cores}"
        return self._run_stress_ng(stressors)

    def measure_scheduler_contention(self):
        result = self.ssh.exec("hackbench -g 20 -l 1000 -s 100")
        match = re.search(r"Time:\s+([0-9\.]+)", result.stdout)
        if match:
            return float(match.group(1))
        print(f"[Warning] hackbench output not recognized or failed: {result.stdout.strip()}")
        return None

    def measure_network_stack_latency(self):
        res_pid = self.ssh.exec("sockperf sr -i 127.0.0.1 -p 11111 > /dev/null 2>&1 & echo $!")
        server_pid = res_pid.stdout.strip()

        time.sleep(1)

        try:
            client_cmd = (
                f"sockperf ping-pong -i 127.0.0.1 -p 11111 -t {self.duration} "
                "--full-log /tmp/sockperf_log.csv"
            )
            result = self.ssh.exec(client_cmd)
            match = re.search(r"percentile\s+99\.000\s*=\s*([0-9\.]+)", result.stdout)
            if match:
                return float(match.group(1))
            print(f"[Warning] sockperf output not recognized or failed:\n{result.stdout.strip()}")
            return None
        finally:
            if server_pid.isdigit():
                self.ssh.exec(f"kill -9 {server_pid} >/dev/null 2>&1")

    def measure_vfs_block_latency(self):
        self.ssh.exec("rm -f /dev/shm/vfs_test*")

        cmd = (
            f"fio --name=vfs_test --directory=/dev/shm --rw=randread --bs=4k "
            f"--ioengine=sync --numjobs={self.cores} --size=50M --time_based "
            f"--runtime={self.duration} --output-format=json"
        )
        result = self.ssh.exec(cmd)

        try:
            data = json.loads(result.stdout)
            return data["jobs"][0]["read"]["clat_ns"]["percentile"]["99.000000"]
        except (KeyError, json.JSONDecodeError):
            print(f"[Warning] fio output not recognized or failed:\n{result.stdout[:200]}...")
            return None

    def get_capability_vector(self, selected_metrics: Optional[Iterable[str]] = None):
        selected = self._normalize_selected_metrics(selected_metrics)
        result = {
            "syscall_ops_sec": None,
            "ctx_switch_ops_sec": None,
            "page_fault_ops_sec": None,
            "mmap_ops_sec": None,
            "sched_contention_sec": None,
            "tcp_loopback_p99_usec": None,
            "vfs_shm_p99_ns": None,
        }

        if "syscall_ops_sec" in selected or "ctx_switch_ops_sec" in selected:
            sys_switch_res = self.measure_syscall_and_switch()
            if "syscall_ops_sec" in selected:
                result["syscall_ops_sec"] = sys_switch_res.get("getpid", 0)
            if "ctx_switch_ops_sec" in selected:
                result["ctx_switch_ops_sec"] = sys_switch_res.get("switch", 0)

        if "page_fault_ops_sec" in selected or "mmap_ops_sec" in selected:
            mem_res = self.measure_memory_management()
            if "page_fault_ops_sec" in selected:
                result["page_fault_ops_sec"] = mem_res.get("fault", 0)
            if "mmap_ops_sec" in selected:
                result["mmap_ops_sec"] = mem_res.get("mmap", 0)

        if "sched_contention_sec" in selected:
            result["sched_contention_sec"] = self.measure_scheduler_contention()

        if "tcp_loopback_p99_usec" in selected:
            result["tcp_loopback_p99_usec"] = self.measure_network_stack_latency()

        if "vfs_shm_p99_ns" in selected:
            result["vfs_shm_p99_ns"] = self.measure_vfs_block_latency()

        return result

    def get_capability_vector_with_repeats(
        self,
        repeats: int = 5,
        interval_sec: int = 1,
        selected_metrics: Optional[Iterable[str]] = None,
    ):
        repeats = max(1, int(repeats))
        selected = self._normalize_selected_metrics(selected_metrics)
        all_runs = []
        metric_names = [
            "syscall_ops_sec",
            "ctx_switch_ops_sec",
            "page_fault_ops_sec",
            "mmap_ops_sec",
            "sched_contention_sec",
            "tcp_loopback_p99_usec",
            "vfs_shm_p99_ns",
        ]

        for i in range(repeats):
            print(f"[Run {i + 1}/{repeats}] Collecting capability vector...")
            run_vec = self.get_capability_vector(selected_metrics=selected)
            all_runs.append(run_vec)
            if i < repeats - 1 and interval_sec > 0:
                time.sleep(interval_sec)

        stats_by_metric = {}
        mean_vector = {}
        for metric in metric_names:
            if metric not in selected:
                stats_by_metric[metric] = {
                    "n": 0,
                    "mean": None,
                    "std": None,
                    "ci95_lower": None,
                    "ci95_upper": None,
                    "ci95_half_width": None,
                    "confidence": 0.0,
                }
                mean_vector[metric] = None
                continue

            values = [run.get(metric) for run in all_runs]
            stats = self._compute_stats(values)
            stats_by_metric[metric] = stats
            mean_vector[metric] = stats["mean"]

        return {
            "repeats": repeats,
            "selected_metrics": sorted(selected),
            "final_mean_vector": mean_vector,
            "metrics_stats": stats_by_metric,
            "raw_runs": all_runs,
        }
