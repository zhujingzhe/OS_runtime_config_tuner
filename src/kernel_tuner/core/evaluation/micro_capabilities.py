from __future__ import annotations

import json
import math
import re
import shlex
import time
from statistics import mean, stdev
from typing import Any, Dict, Iterable, Optional, Set

from ...remote.loadconfig import load_remote_config, resolve_remote_settings
from ...remote.ssh_manager import SSHManager


MICRO_METRIC_DIRECTIONS: Dict[str, str] = {
    "sysbench_cpu_events_sec": "higher",
    "sysbench_memory_mib_sec": "higher",
    "sysbench_threads_avg_latency_ms": "lower",
    "stream_triad_mib_sec": "higher",
    "schbench_wakeup_p99_usec": "lower",
    "schbench_wakeup_p999_usec": "lower",
    "netperf_tcp_rr_trans_sec": "higher",
    "netperf_tcp_stream_mbps": "higher",
    "fio_randread_iops": "higher",
    "fio_randread_clat_p99_usec": "lower",
}


class MicroSystemCapabilities:
    """Short-cycle micro benchmark suite for boot/sysctl/sysfs tuning."""

    def __init__(
        self,
        duration_per_test: int = 10,
        fio_workdir: str = "/var/tmp/kernel_tuner_fio",
        netperf_port: int = 12865,
    ):
        self.duration = max(3, int(duration_per_test))
        self.fio_workdir = fio_workdir
        self.netperf_port = int(netperf_port)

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
        self.cores = max(1, int(result.stdout.strip() or 1))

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
            t_crit = MicroSystemCapabilities._t_critical_95(n)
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
        return set(MICRO_METRIC_DIRECTIONS.keys())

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

    def _run(self, cmd: str, timeout: Optional[int] = None) -> str:
        try:
            res = self.ssh.exec(cmd, timeout=timeout)
            if res.rc != 0:
                print(f"[Warning] command failed rc={res.rc}: {cmd}\n{res.stdout[:300]}")
                return ""
            return res.stdout
        except Exception as e:
            print(f"[Warning] command exception: {cmd} -> {e}")
            return ""

    @staticmethod
    def _search_float(pattern: str, text: str) -> Optional[float]:
        match = re.search(pattern, text, re.IGNORECASE | re.MULTILINE)
        if not match:
            return None
        try:
            return float(match.group(1))
        except Exception:
            return None

    @staticmethod
    def _extract_last_numeric_line_last_value(text: str) -> Optional[float]:
        for line in reversed(text.splitlines()):
            value = line.strip()
            if not value:
                continue
            nums = re.findall(r"[-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?", value)
            if nums:
                try:
                    return float(nums[-1])
                except Exception:
                    continue
        return None

    @staticmethod
    def _extract_netperf_rr_tps(text: str) -> Optional[float]:
        if not text:
            return None

        # Some netperf versions print an explicit transaction-rate line.
        explicit = re.search(r"Transaction\s+Rate\s*[:=]?\s*([0-9]+(?:\.[0-9]+)?)", text, re.IGNORECASE)
        if explicit:
            try:
                return float(explicit.group(1))
            except Exception:
                pass

        # Fallback: parse the data row right after the throughput header.
        lines = text.splitlines()
        for i, line in enumerate(lines):
            if "Transaction Rate" in line:
                for j in range(i + 1, min(i + 6, len(lines))):
                    candidate = lines[j].strip()
                    if not candidate:
                        continue
                    nums = re.findall(r"[-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?", candidate)
                    if nums:
                        try:
                            return float(nums[-1])
                        except Exception:
                            continue

        # Prefer canonical netperf result row:
        # SendSock RecvSock Req Resp Elapsed Rate
        # e.g. "16384 131072 1 1 8.00 90126.15"
        row_candidates: list[tuple[float, float]] = []
        for line in lines:
            candidate = line.strip()
            if not candidate:
                continue
            nums = re.findall(r"[-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?", candidate)
            if len(nums) < 6:
                continue
            try:
                elapsed = float(nums[-2])
                rate = float(nums[-1])
            except Exception:
                continue
            if elapsed > 0 and rate > 0:
                row_candidates.append((elapsed, rate))

        if row_candidates:
            # Pick the row with largest elapsed, usually the real test row.
            row_candidates.sort(key=lambda item: item[0], reverse=True)
            return row_candidates[0][1]

        # Last resort: trailing numeric from non-header lines.
        for line in reversed(lines):
            candidate = line.strip()
            if not candidate:
                continue
            if re.search(r"AF_INET|Local /Remote|Socket Size|bytes|per sec|Throughput", candidate, re.IGNORECASE):
                continue
            nums = re.findall(r"[-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?", candidate)
            if nums:
                try:
                    return float(nums[-1])
                except Exception:
                    continue
        return None

    def measure_sysbench_cpu(self) -> Optional[float]:
        cmd = (
            f"sysbench cpu --threads={self.cores} --time={self.duration} "
            "--cpu-max-prime=20000 run"
        )
        out = self._run(cmd, timeout=self.duration + 20)
        return self._search_float(r"events per second:\s*([0-9.]+)", out)

    def measure_sysbench_memory(self) -> Optional[float]:
        cmd = (
            f"sysbench memory --threads={self.cores} --time={self.duration} "
            "--memory-block-size=1M --memory-total-size=0 run"
        )
        out = self._run(cmd, timeout=self.duration + 20)
        mib_per_sec = self._search_float(r"\(([0-9.]+)\s*MiB/sec\)", out)
        if mib_per_sec is None:
            mib_per_sec = self._search_float(r"\(([0-9.]+)\s*MB/sec\)", out)
        return mib_per_sec

    def measure_sysbench_threads_latency(self) -> Optional[float]:
        cmd = (
            f"sysbench threads --threads={self.cores} --time={self.duration} "
            "--thread-yields=100 --thread-locks=8 run"
        )
        out = self._run(cmd, timeout=self.duration + 20)
        return self._search_float(r"avg:\s*([0-9.]+)", out)

    def measure_stream_triad(self) -> Optional[float]:
        out = self._run("stream", timeout=self.duration + 20)
        triad = self._search_float(r"Triad:\s*([0-9.]+)", out)
        if triad is None:
            triad = self._search_float(r"Triad\s+([0-9.]+)", out)
        return triad

    def measure_schbench(self) -> Dict[str, Optional[float]]:
        cmd = f"schbench -m 2 -t {self.cores} -r {self.duration}"
        out = self._run(cmd, timeout=self.duration + 20)
        p99 = self._search_float(r"p99[^0-9]*([0-9.]+)\s*us", out)
        if p99 is None:
            p99 = self._search_float(r"99(?:\.0+)?(?:th|%)\s*[:=]\s*([0-9.]+)", out)

        p999 = self._search_float(r"p999[^0-9]*([0-9.]+)\s*us", out)
        if p999 is None:
            p999 = self._search_float(r"99\.9(?:th|%)\s*[:=]\s*([0-9.]+)", out)

        return {
            "schbench_wakeup_p99_usec": p99,
            "schbench_wakeup_p999_usec": p999,
        }

    def measure_netperf(self) -> Dict[str, Optional[float]]:
        self._run(f"netserver -D -p {self.netperf_port}")
        time.sleep(0.5)

        rr_cmd = (
            f"netperf -H 127.0.0.1 -p {self.netperf_port} -l {self.duration} "
            "-t TCP_RR -- -r 1,1"
        )
        stream_cmd = (
            f"netperf -H 127.0.0.1 -p {self.netperf_port} -l {self.duration} "
            "-t TCP_STREAM"
        )

        rr_out = self._run(rr_cmd, timeout=self.duration + 20)
        stream_out = self._run(stream_cmd, timeout=self.duration + 20)

        rr_tps = self._extract_netperf_rr_tps(rr_out)
        stream_mbps = self._extract_last_numeric_line_last_value(stream_out)

        self._run("pkill -f '^netserver' >/dev/null 2>&1 || true")
        return {
            "netperf_tcp_rr_trans_sec": rr_tps,
            "netperf_tcp_stream_mbps": stream_mbps,
        }

    def measure_fio_real_disk(self) -> Dict[str, Optional[float]]:
        quoted_dir = shlex.quote(self.fio_workdir)
        filename = f"{self.fio_workdir}/kt_fio.dat"
        quoted_file = shlex.quote(filename)
        self._run(f"mkdir -p {quoted_dir}")

        cmd = (
            "fio --name=kt_randread "
            f"--filename={quoted_file} "
            "--rw=randread --bs=4k --ioengine=libaio --direct=1 "
            "--iodepth=32 --numjobs=1 --size=512M --time_based "
            f"--runtime={self.duration} --group_reporting=1 --output-format=json"
        )
        out = self._run(cmd, timeout=self.duration + 60)

        iops = None
        p99_usec = None
        try:
            data = json.loads(out)
            read_part = data["jobs"][0]["read"]
            if read_part.get("iops") is not None:
                iops = float(read_part.get("iops"))

            p99_ns = read_part.get("clat_ns", {}).get("percentile", {}).get("99.000000")
            if p99_ns is not None:
                p99_usec = float(p99_ns) / 1000.0
        except Exception:
            print(f"[Warning] fio json parse failed: {out[:240]}")

        self._run(f"rm -f {quoted_file}")
        return {
            "fio_randread_iops": iops,
            "fio_randread_clat_p99_usec": p99_usec,
        }

    def get_capability_vector(self, selected_metrics: Optional[Iterable[str]] = None):
        selected = self._normalize_selected_metrics(selected_metrics)
        result = {name: None for name in self._all_metric_names()}

        if "sysbench_cpu_events_sec" in selected:
            result["sysbench_cpu_events_sec"] = self.measure_sysbench_cpu()

        if "sysbench_memory_mib_sec" in selected:
            result["sysbench_memory_mib_sec"] = self.measure_sysbench_memory()

        if "sysbench_threads_avg_latency_ms" in selected:
            result["sysbench_threads_avg_latency_ms"] = self.measure_sysbench_threads_latency()

        if "stream_triad_mib_sec" in selected:
            result["stream_triad_mib_sec"] = self.measure_stream_triad()

        if "schbench_wakeup_p99_usec" in selected or "schbench_wakeup_p999_usec" in selected:
            result.update(self.measure_schbench())

        if "netperf_tcp_rr_trans_sec" in selected or "netperf_tcp_stream_mbps" in selected:
            result.update(self.measure_netperf())

        if "fio_randread_iops" in selected or "fio_randread_clat_p99_usec" in selected:
            result.update(self.measure_fio_real_disk())

        return result

    def get_capability_vector_with_repeats(
        self,
        repeats: int = 3,
        interval_sec: int = 2,
        selected_metrics: Optional[Iterable[str]] = None,
    ):
        repeats = max(1, int(repeats))
        selected = self._normalize_selected_metrics(selected_metrics)
        metric_names = sorted(self._all_metric_names())

        all_runs = []
        for i in range(repeats):
            print(f"[Run {i + 1}/{repeats}] Collecting micro capability vector...")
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