import gymnasium as gym
import numpy as np
from gymnasium import spaces
import json
import sys
import time
import logging
from pathlib import Path

# Add project root to path
# This file is in strategies/rl/env.py -> root is ../../

from kernel_tuner.remote.loadconfig import load_remote_config, resolve_remote_settings
from kernel_tuner.remote.ssh_manager import SSHManager
from kernel_tuner.actuators.grub_controller import GrubController
from kernel_tuner.core.evaluation.benchmark import ApacheBenchmark

logger = logging.getLogger(__name__)


class KernelGenericEnv(gym.Env):
    """
    A Gym environment for Kernel Tuning.
    Treats all parameters as continuous values in [-1, 1] for PPO compatibility.
    """

    def __init__(self, search_space_path=None, headless=False):
        super().__init__()

        if search_space_path is None:
            search_space_path = (
                project_root / "remote_tuning" / "config" / "search_space.json"
            )

        self.search_space_path = search_space_path
        with open(self.search_space_path, "r") as f:
            full_space = json.load(f)

        # Filter valid parameters
        self.params_config = []
        self.param_names = []

        for name, info in full_space.items():
            if info["type"] == "categorical":
                if "choices" in info and len(info["choices"]) > 0:
                    self.params_config.append(
                        {
                            "name": name,
                            "type": "categorical",
                            "choices": info["choices"],
                        }
                    )
                    self.param_names.append(name)
            elif info["type"] == "int":
                if "min" in info and "max" in info:
                    self.params_config.append(
                        {
                            "name": name,
                            "type": "int",
                            "min": info["min"],
                            "max": info["max"],
                        }
                    )
                    self.param_names.append(name)

        self.n_params = len(self.params_config)
        print(f"Initialized KernelGenericEnv with {self.n_params} parameters.")

        # Action space: continuous vector [-1, 1]
        self.action_space = spaces.Box(
            low=-1.0, high=1.0, shape=(self.n_params,), dtype=np.float32
        )

        # Observation space: same as action space (current config)
        self.observation_space = spaces.Box(
            low=-1.0, high=1.0, shape=(self.n_params,), dtype=np.float32
        )

        self.current_state = np.zeros(self.n_params, dtype=np.float32)

        # Connection setup
        self.ssh = None
        self.headless = headless
        if not self.headless:
            self._connect()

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
            print("SSH Connected successfully.")
        except Exception as e:
            print(f"Failed to connect via SSH: {e}")
            self.ssh = None

    def _decode_action(self, action):
        """Convert continuous action [-1, 1] to actual parameter values"""
        decoded = {}
        for idx, val in enumerate(action):
            conf = self.params_config[idx]
            name = conf["name"]

            # Clip value to be safe
            val = np.clip(val, -1.0, 1.0)

            if conf["type"] == "categorical":
                # Map [-1, 1] -> [0, len-1]
                n_choices = len(conf["choices"])
                # Normalize from [-1, 1] to [0, 1]
                norm = (val + 1) / 2
                # Stratify
                choice_idx = int(norm * n_choices)
                if choice_idx == n_choices:  # Handle edge case 1.0
                    choice_idx = n_choices - 1
                decoded[name] = conf["choices"][choice_idx]

            elif conf["type"] == "int":
                # Map [-1, 1] -> [min, max]
                low, high = conf["min"], conf["max"]
                # Normalize [-1, 1] -> [0, 1]
                norm = (val + 1) / 2
                scaled = low + norm * (high - low)
                decoded[name] = int(round(scaled))

        return decoded

    def encode_action(self, params):
        """Convert actual parameter values to continuous action [-1, 1]"""
        action = np.zeros(self.n_params, dtype=np.float32)
        for idx in range(self.n_params):
            conf = self.params_config[idx]
            name = conf["name"]
            
            if name not in params:
                # Default to 0.0 for missing params to avoid crashes
                action[idx] = 0.0 
                continue

            val = params[name]
            
            if conf["type"] == "categorical":
                choices = conf["choices"]
                if val in choices:
                    choice_idx = choices.index(val)
                    n_choices = len(choices)
                    # Pick the center of the bin for the choice
                    # norm range [0, 1] mapped from indices [0, n-1]
                    norm = (choice_idx + 0.5) / n_choices
                    action[idx] = norm * 2 - 1
                else:
                    action[idx] = 0.0
                    
            elif conf["type"] == "int":
                min_v, max_v = conf["min"], conf["max"]
                # Normalize [-1, 1]
                # Avoid division by zero
                if max_v > min_v:
                    norm = (val - min_v) / (max_v - min_v)
                else:
                    norm = 0.5
                action[idx] = norm * 2 - 1
                
        return np.clip(action, -1.0, 1.0)

    def _log_result(self, params, score):
        from datetime import datetime

        record = {
            "timestamp": datetime.now().isoformat(),
            "benchmark": "apache_bench",
            "score": score,
            "params": params,
            "strategy": "ppo",
        }
        log_path = project_root / "remote_tuning" / "tuning_history.jsonl"
        try:
            with open(log_path, "a", encoding="utf-8") as f:
                f.write(json.dumps(record, ensure_ascii=False) + "\n")
        except Exception as e:
            print(f"Failed to log: {e}")

    def step(self, action):
        decoded_params = self._decode_action(action)

        # Save current "action" as state
        self.current_state = action

        reward = 0.0
        info = {"params": decoded_params}

        if self.ssh:
            try:
                # Apply params
                controller = GrubController(self.ssh)
                # Use kexec for speed
                controller.apply_via_kexec(decoded_params)

                # Wait for reboot/network
                time.sleep(15)

                # Benchmark
                evaluator = ApacheBenchmark(self.ssh)
                score = evaluator.run()

                # Reward is simply the score (RPS)
                # We might want to normalize it? For now raw score.
                reward = float(score)
                info["score"] = score

                self._log_result(decoded_params, score)

            except Exception as e:
                print(f"Error during step: {e}")
                reward = 0.0  # Punishment for failure

                self._log_result(decoded_params, 0.0)

                # Optionally try to reconnect?
                try:
                    self.ssh.close()
                    time.sleep(5)
                    self._connect()
                except:
                    pass
        else:
            # Mock mode or failure mode
            print("No SSH connection, returning 0 reward")
            reward = 0.0

        # Tuner step is usually 1 step per episode in simple bandit setting,
        # but in PPO we might want to let it walk.
        # Ideally, we want to find the best state.
        # Let's say an episode length is defined by the wrapper or trainer.
        # We just return terminated=False usually, until a limit is hit.
        terminated = False
        truncated = False

        return self.current_state, reward, terminated, truncated, info

    def reset(self, seed=None, options=None):
        super().reset(seed=seed)
        # Reset state to random or zeros
        # Here we start with a random guess or zero (center)
        self.current_state = self.np_random.uniform(
            -1, 1, size=(self.n_params,)
        ).astype(np.float32)

        info = {}
        return self.current_state, info

    def close(self):
        if self.ssh:
            self.ssh.close()
