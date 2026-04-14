import json
import sys
import re
import time
import math
from statistics import mean, stdev
from pathlib import Path

# Add src to sys.path to import kernel_tuner modules
project_root = Path(__file__).resolve().parents[2]
sys.path.append(str(project_root / "src"))

from kernel_tuner.remote.ssh_manager import SSHManager
from kernel_tuner.remote.loadconfig import load_remote_config, resolve_remote_settings

class OSSystemCapabilities:
    def __init__(self, duration_per_test=5):
        self.duration = duration_per_test
        self.json_out = "/tmp/os_observer_metrics.json"

        # Initialize SSH Manager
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
        
        # Get remote cores
        result = self.ssh.exec("nproc")
        self.cores = int(result.stdout.strip())

    @staticmethod
    def _t_critical_95(n):
        """双侧 95% 置信区间 t 临界值（小样本使用 t，大样本近似 1.96）"""
        if n <= 1:
            return 0.0
        dof = n - 1
        t_table = {
            1: 12.706, 2: 4.303, 3: 3.182, 4: 2.776, 5: 2.571,
            6: 2.447, 7: 2.365, 8: 2.306, 9: 2.262, 10: 2.228,
            11: 2.201, 12: 2.179, 13: 2.160, 14: 2.145, 15: 2.131,
            16: 2.120, 17: 2.110, 18: 2.101, 19: 2.093, 20: 2.086,
            21: 2.080, 22: 2.074, 23: 2.069, 24: 2.064, 25: 2.060,
            26: 2.056, 27: 2.052, 28: 2.048, 29: 2.045, 30: 2.042,
        }
        return t_table.get(dof, 1.96)

    @staticmethod
    def _compute_stats(values):
        """计算均值、标准差、95%CI 和稳定性置信度（0~1，越高越稳定）"""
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

    def _run_stress_ng(self, stressors):
        """通用 stress-ng 执行与解析方法（兼容含有无 --json 参数版本）"""
        results = {}
        cmd = f"stress-ng {stressors} --timeout {self.duration}s --metrics-brief --json {self.json_out}"
        result = self.ssh.exec(cmd)
        
        used_json = True
        if result.rc != 0 and "unrecognized option '--json'" in result.stdout:
            # Fallback to textual metrics-brief
            used_json = False
            cmd = f"stress-ng {stressors} --timeout {self.duration}s --metrics-brief"
            result = self.ssh.exec(cmd)
        
        if result.rc != 0:
            print(f"[Warning] stress-ng failed with code {result.rc}: {result.stdout}")
            return results

        if used_json:
            read_cmd = f"cat {self.json_out}"
            json_res = self.ssh.exec(read_cmd)
            try:
                data = json.loads(json_res.stdout)
                for metric in data.get('metrics', []):
                    # Prefer per-second metric, fallback to total ops
                    val = metric.get('bogo-ops-per-second-usr-sys-time', metric.get('bogo-ops'))
                    results[metric['stressor']] = float(val)
            except Exception as e:
                print(f"[Warning] Failed to parse stress-ng JSON: {e}")
        else:
            # Parse text fallback
            for line in result.stdout.splitlines():
                line = line.strip()
                if not line:
                    continue
                if "info:" in line:
                    parts = line.split("info:")[1].strip().split()
                    # Example layout: ['[28791]', 'cpu', '8515', '5.02', '5.01', '0.00', '1697.60', '1699.60']
                    if len(parts) > 3:
                        stressor_name = parts[1]
                        try:
                            # Try to extract the ops/s (usually at the end), otherwise fallback to bogo ops
                            if len(parts) >= 8:
                                val = float(parts[-1])
                            else:
                                val = float(parts[2])
                            results[stressor_name] = val
                        except ValueError:
                            pass
        return results

    def measure_syscall_and_switch(self):
        """1. 测试基础系统调用与上下文切换吞吐量 (越高越好)"""
        # We try a small set of stressors in order for compatibility with older versions of stress-ng
        stressor_candidates = ["getpid", "syscall", "cpu"]
        for sys_stressor in stressor_candidates:
            stressors = f"--{sys_stressor} 1 --switch {self.cores}"
            res = self._run_stress_ng(stressors)
            if res and sys_stressor in res:
                # Normalize the key so it's always 'getpid' compatible in the output
                res['getpid'] = res[sys_stressor]
                return res
        return {}

    def measure_memory_management(self):
        """2. 测试缺页中断与内存映射吞吐量 (越高越好)"""
        stressors = f"--fault {self.cores} --mmap {self.cores}"
        return self._run_stress_ng(stressors)

    def measure_scheduler_contention(self):
        """3. 测试调度器极高并发锁争用耗时 (越低越好)"""
        cmd = "hackbench -g 20 -l 1000 -s 100"
        result = self.ssh.exec(cmd)
        match = re.search(r"Time:\s+([0-9\.]+)", result.stdout)
        if match:
            return float(match.group(1))
        # hackbench might not be installed, return None gracefully
        print(f"[Warning] hackbench output not recognized or failed: {result.stdout.strip()}")
        return None

    def measure_network_stack_latency(self):
        """4. 测试纯软件 TCP 协议栈 P99 延迟 (越低越好)"""
        # Start server in background remotely and get PID
        server_cmd = "sockperf sr -i 127.0.0.1 -p 11111 > /dev/null 2>&1 & echo $!"
        res_pid = self.ssh.exec(server_cmd)
        server_pid = res_pid.stdout.strip()
        
        time.sleep(1) 
        
        try:
            # We must specify a file name for --full-log in some sockperf versions
            client_cmd = f"sockperf ping-pong -i 127.0.0.1 -p 11111 -t {self.duration} --full-log /tmp/sockperf_log.csv"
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
        """5. 测试基于内存文件系统的 VFS 层 P99 延迟 (越低越好，单位 ns)"""
        cleanup_cmd = "rm -f /dev/shm/vfs_test*"
        self.ssh.exec(cleanup_cmd)
        
        cmd = (f"fio --name=vfs_test --directory=/dev/shm --rw=randread --bs=4k "
               f"--ioengine=sync --numjobs={self.cores} --size=50M --time_based "
               f"--runtime={self.duration} --output-format=json")
        result = self.ssh.exec(cmd)
        
        try:
            data = json.loads(result.stdout)
            p99_ns = data['jobs'][0]['read']['clat_ns']['percentile']['99.000000']
            return p99_ns
        except (KeyError, json.JSONDecodeError):
            print(f"[Warning] fio output not recognized or failed:\n{result.stdout[:200]}...")
            return None

    def get_capability_vector(self):
        """获取完整的系统能力特征向量 M"""
        sys_switch_res = self.measure_syscall_and_switch()
        mem_res = self.measure_memory_management()
        
        vector = {
            # 基础算力与调度 (吞吐，越高越好)
            "syscall_ops_sec": sys_switch_res.get('getpid', 0),
            "ctx_switch_ops_sec": sys_switch_res.get('switch', 0),
            
            # 内存管理 (吞吐，越高越好)
            "page_fault_ops_sec": mem_res.get('fault', 0),
            "mmap_ops_sec": mem_res.get('mmap', 0),
            
            # 并发与争用 (延迟，越低越好)
            "sched_contention_sec": self.measure_scheduler_contention(),
            
            # 纯软件协议栈 (延迟，越低越好)
            "tcp_loopback_p99_usec": self.measure_network_stack_latency(),
            
            # 虚拟文件系统 (延迟，越低越好)
            "vfs_shm_p99_ns": self.measure_vfs_block_latency()
        }
        return vector

    def get_capability_vector_with_repeats(self, repeats=5, interval_sec=1):
        """重复采样并汇总统计。

        - 用 mean 作为最终衡量值
        - 同时输出 std、95%CI 和 confidence（稳定性置信度）
        """
        repeats = max(1, int(repeats))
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
            run_vec = self.get_capability_vector()
            all_runs.append(run_vec)
            if i < repeats - 1 and interval_sec > 0:
                time.sleep(interval_sec)

        stats_by_metric = {}
        mean_vector = {}
        for metric in metric_names:
            values = [run.get(metric) for run in all_runs]
            stats = self._compute_stats(values)
            stats_by_metric[metric] = stats
            mean_vector[metric] = stats["mean"]

        return {
            "repeats": repeats,
            "final_mean_vector": mean_vector,
            "metrics_stats": stats_by_metric,
            "raw_runs": all_runs,
        }

if __name__ == "__main__":
    repeats = 12
    duration_per_test = 15
    print(f"Gathering OS Capability Vector with repeats={repeats}, duration_per_test={duration_per_test}s...")
    caps = OSSystemCapabilities(duration_per_test=duration_per_test)
    summary = caps.get_capability_vector_with_repeats(repeats=repeats, interval_sec=1)
    
    print("\n=== System Capability Mean Vector (used for evaluation) ===")
    print(json.dumps(summary["final_mean_vector"], indent=4))

    print("\n=== Per-Metric Statistics (std / 95% CI / confidence) ===")
    print(json.dumps(summary["metrics_stats"], indent=4))
