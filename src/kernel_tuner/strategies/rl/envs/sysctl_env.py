import gymnasium as gym
import numpy as np
from gymnasium import spaces
import json
import sys
import time
import logging
from pathlib import Path

# Add project root to path
project_root = Path(__file__).resolve().parents[2]
sys.path.append(str(project_root))

from tools.remote.loadconfig import load_remote_config, resolve_remote_settings
from tools.remote.ssh_manager import SSHManager
from tools.remote.sysctl_process import SysctlParamConverter, SysctlActuator
from remote_tuning.evaluation.benchmark import ApacheBenchmark

logger = logging.getLogger(__name__)


class NetworkCrashError(Exception):
    """Raised when the target machine network is irretrievably down."""

    pass


class SysctlEnv(gym.Env):
    """
    A Gym environment for Sysctl Kernel Tuning.
    Uses SysctlParamConverter to map continuous [-1, 1] actions to sysctl parameters.
    """

    def __init__(self, search_space_path=None, headless=False):
        super().__init__()

        if search_space_path is None:
            search_space_path = (
                project_root
                / "turningpool"
                / "filter"
                / "sysctl_optimization_space.json"
            )

        self.converter = SysctlParamConverter(search_space_path)
        self.n_params = self.converter.n_params

        print(f"Initialized SysctlEnv with {self.n_params} parameters.")

        # Action space: continuous vector [-1, 1]
        self.action_space = spaces.Box(
            low=-1.0, high=1.0, shape=(self.n_params,), dtype=np.float32
        )

        # Observation space: same as action space (current config state)
        self.observation_space = spaces.Box(
            low=-1.0, high=1.0, shape=(self.n_params,), dtype=np.float32
        )

        self.current_state = np.zeros(self.n_params, dtype=np.float32)

        # Connection setup
        self.ssh = None
        self.actuator = None
        self.headless = headless
        self.baseline_mean = 0.0
        self.baseline_std = 1.0  # Avoid div by zero

        if not self.headless:
            self._connect()
            self._calibrate()

    def _calibrate(self):
        """
        Measure baseline performance by resetting to default and running benchmark 10 times.
        Calculates mean and standard deviation for Z-score normalization.
        """
        print("Calibrating baseline performance (10 runs to estimate noise)...")

        if self.ssh and self.actuator:
            try:
                # Ensure clean state
                if not self.actuator.reset_env():
                    print("Warning: Failed to reset env during calibration.")

                # Wait for system to settle
                time.sleep(5)

                scores = []
                evaluator = ApacheBenchmark(self.ssh)

                for i in range(10):
                    print(f"Calibration run {i+1}/10...")
                    s = evaluator.run()
                    if s > 0:
                        scores.append(s)
                    time.sleep(1)

                if scores:
                    self.baseline_mean = np.mean(scores)
                    self.baseline_std = np.std(scores)
                    print(
                        f"Calibration complete. Baseline Mean: {self.baseline_mean:.2f}, Std: {self.baseline_std:.2f}"
                    )
                    # Safety check for very stable system (std close to 0)
                    if self.baseline_std < 1.0:
                        self.baseline_std = 1.0
                        print("Std too small, clamping to 1.0 for numerical stability.")
                else:
                    print("Calibration failed (all runs 0). Setting mean=1.0, std=1.0")
                    self.baseline_mean = 1.0
                    self.baseline_std = 1.0

            except Exception as e:
                print(f"Calibration failed with exception: {e}")
                self.baseline_mean = 1.0
                self.baseline_std = 1.0
        else:
            print("Skipping calibration (no connection). Setting baseline defaults.")
            self.baseline_mean = 1.0
            self.baseline_std = 1.0

    def _connect(self):
        try:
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
            self.actuator = SysctlActuator(self.ssh)
            print("SSH Connected successfully.")
        except Exception as e:
            print(f"Failed to connect via SSH: {e}")
            self.ssh = None
            self.actuator = None

    def _log_result(self, params, score):
        from datetime import datetime

        record = {
            "timestamp": datetime.now().isoformat(),
            "benchmark": "apache_bench",
            "score": score,
            "params": params,
            "strategy": "ppo_sysctl",
        }
        log_path = project_root / "remote_tuning" / "tuning_history_sysctl.jsonl"
        try:
            with open(log_path, "a", encoding="utf-8") as f:
                f.write(json.dumps(record, ensure_ascii=False) + "\n")
        except Exception as e:
            print(f"Failed to log: {e}")

    # 新增方法：记录每次尝试的参数
    def _log_step_params(self, params):
        """记录每一步尝试的参数到日志文件，用于审计和调试"""
        from datetime import datetime

        log_file = project_root / "strategies" / "rl" / "logs" / "applied_params.jsonl"

        # 确保日志目录存在
        log_file.parent.mkdir(parents=True, exist_ok=True)

        record = {
            "timestamp": datetime.now().isoformat(),
            "event": "apply_params",
            "params": params,
        }

        try:
            with open(log_file, "a", encoding="utf-8") as f:
                f.write(json.dumps(record, ensure_ascii=False) + "\n")
        except Exception as e:
            print(f"Failed to log applied params: {e}")

    def _log_crash(self, params):
        from datetime import datetime

        record = {
            "timestamp": datetime.now().isoformat(),
            "reason": "Network Crash",
            "params": params,
        }
        log_path = project_root / "remote_tuning" / "crash_history.jsonl"
        try:
            with open(log_path, "a", encoding="utf-8") as f:
                f.write(json.dumps(record, ensure_ascii=False) + "\n")
            print(f"CRITICAL: Crash params logged to {log_path}")
        except Exception as e:
            print(f"Failed to log crash: {e}")

    def step(self, action):
        decoded_params = self.converter.decode_action(action)

        # Save current "action" as state
        self.current_state = action

        # 记录本次应用参数
        self._log_step_params(decoded_params)

        reward = 0.0
        info = {"params": decoded_params}

        if self.ssh and self.actuator:
            try:
                # 1. Reset Environment (Clean slate)
                # For sysctl, we usually want to apply on top of default or reset first?
                # User requirement: "可以使用sudo sysctl --system --load=/dev/null恢复环境。"
                # We do this every step to ensure independence, although it adds overhead.
                # Since sysctl applies immediately without reboot, it is fast.
                if not self.actuator.reset_env():
                    print("Warning: verification of env reset failed, but continuing.")

                # 2. Apply params
                success = self.actuator.apply_params(decoded_params)

                if not success:
                    print("Failed to apply parameters.")
                    # Penalty for invalid configuration
                    reward = -0.5
                    self._log_result(decoded_params, 0.0)
                else:
                    # 3. Benchmark
                    # Allow system to settle slightly? Sysctl is instant usually.
                    time.sleep(3)  # Wait 3s as requested

                    evaluator = ApacheBenchmark(self.ssh)
                    score = evaluator.run()

                    # Z-score Normalization with Clipping
                    # Reward = (Score - Mean) / Std
                    # This tells us how many standard deviations we improved.
                    if self.baseline_std > 0:
                        z_score = (score - self.baseline_mean) / self.baseline_std
                        # We clip reward to [-2, 2] to prevent outlier spikes destabilizing PPO
                        reward = np.clip(z_score, -2.0, 2.0)
                    else:
                        reward = 0.0

                    # Optional: Add small penalty for failed measurement (if score 0, z_score might be huge negative)
                    if score <= 0:
                        reward = -2.0

                    info["score"] = score

                    self._log_result(decoded_params, score)
            except TimeoutError:
                print("Operation Timed Out!")
                self._log_crash(decoded_params)
                raise NetworkCrashError(
                    "Timeout detected (possible network crash). Stopping experiment."
                )

            except Exception as e:
                print(f"Error during step: {e}")
                reward = 0.0
                self._log_result(decoded_params, 0.0)

                # Reconnect strategy
                print("Connection lost. Attempting to reconnect...")
                try:
                    self.ssh.close()
                except:
                    pass

                time.sleep(10)  # Wait for network to potentially come back
                self._connect()

                if self.ssh is None:
                    print("Reconnection failed. The network is down.")
                    self._log_crash(decoded_params)
                    raise NetworkCrashError(
                        "Target machine network crashed. Stopping experiment."
                    )

        else:
            print("No SSH connection available.")
            self._log_crash(decoded_params)
            raise NetworkCrashError("No SSH connection. Cannot proceed.")

        terminated = False
        truncated = False

        return self.current_state, reward, terminated, truncated, info

    def reset(self, seed=None, options=None):
        super().reset(seed=seed)

        # Initialize with random state or zero state
        self.current_state = self.np_random.uniform(
            -1, 1, size=(self.n_params,)
        ).astype(np.float32)

        # Ideally, we should also reset the remote machine environment here
        if self.ssh and self.actuator:
            self.actuator.reset_env()

        info = {}
        return self.current_state, info

    def close(self):
        if self.ssh:
            self.ssh.close()
