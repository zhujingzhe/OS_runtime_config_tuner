import json
import numpy as np
import logging


class SysctlParamConverter:
    """
    Handles conversion between PPO action space [-1, 1]
    and actual sysctl parameter values based on the provided JSON schema.
    """

    def __init__(self, params_json_path):
        self.params_json_path = params_json_path
        self._load_params()

    def _load_params(self):
        with open(self.params_json_path, "r") as f:
            self.params_data = json.load(f)

        self.params_config = []
        self.param_names = []

        for entry in self.params_data:
            name = entry["name"]
            value_space = entry.get("value_space", {})
            p_type = value_space.get("type", "Continuous")  # Default to Continuous

            config = {"name": name, "type": p_type}

            if p_type == "Continuous":
                r = value_space.get("range", {})
                config["min"] = r.get("min", 0)
                config["max"] = r.get("max", 1)
                config["step"] = r.get("step", 1)
                # Determine if int or float? Usually sysctl are ints, but let's check step
                # If step is float or values are float, treat as float.
                # Sysctl is almost always string-represented, but logical types matters.
                config["is_float"] = isinstance(config["step"], float) or isinstance(
                    config["min"], float
                )

            elif p_type in ["Discrete", "Categorical"]:
                opts = value_space.get("options", [])
                config["options"] = opts

            self.params_config.append(config)
            self.param_names.append(name)

    @property
    def n_params(self):
        return len(self.params_config)

    def decode_action(self, action):
        """
        Convert continuous action vector [-1, 1] to dict {param_name: value}
        """
        decoded = {}
        for idx, val in enumerate(action):
            if idx >= len(self.params_config):
                break

            conf = self.params_config[idx]
            name = conf["name"]

            # Clip value to ensure it is in [-1, 1]
            val = np.clip(val, -1.0, 1.0)

            if conf["type"] == "Continuous":
                # Map [-1, 1] -> [min, max]
                low, high = conf["min"], conf["max"]
                step = conf["step"]

                # Normalize [-1, 1] -> [0, 1]
                norm = (val + 1) / 2

                # Scale
                scaled = low + norm * (high - low)

                # Apply Step
                if step > 0:
                    steps = round((scaled - low) / step)
                    final_val = low + steps * step
                else:
                    final_val = scaled

                # Clip again to be safe
                final_val = max(low, min(high, final_val))

                if not conf.get("is_float", False):
                    decoded[name] = int(final_val)
                else:
                    decoded[name] = final_val

            elif conf["type"] in ["Discrete", "Categorical"]:
                options = conf["options"]
                if not options:
                    continue

                n_opts = len(options)
                # Map [-1, 1] -> [0, n_opts-1]
                norm = (val + 1) / 2
                opt_idx = int(norm * n_opts)
                if opt_idx == n_opts:
                    opt_idx = n_opts - 1

                decoded[name] = options[opt_idx]

        # Convert all to strings for sysctl
        return {k: str(v) for k, v in decoded.items()}


class SysctlActuator:
    """
    Handles interaction with the remote host for sysctl parameters.
    """

    def __init__(self, ssh_manager):
        self.ssh = ssh_manager
        self.logger = logging.getLogger(__name__)

    def apply_params(self, params_dict):
        """
        Apply parameters using likely `sysctl -w key=value` or writing to a file.
        For large numbers of parameters, writing to a conf file is safer and cleaner.
        """
        if not params_dict:
            return True

        # Construct content for a temporary sysctl.conf
        conf_lines = []
        for k, v in params_dict.items():
            # Basic sanitization
            safe_v = str(v).strip().replace('"', '\\"')
            conf_lines.append(f"{k}={safe_v}")

        conf_content = "\n".join(conf_lines)

        remote_path = "/tmp/tuning_sysctl.conf"

        try:
            # 1. Upload config file
            # Use self.ssh.exec for constructing file because we want sudo permissions if destination is protected
            # or just write to /tmp first. SSHManager has upload_file.

            local_temp_path = "temp_sysctl.conf"
            with open(local_temp_path, "w") as f:
                f.write(conf_content)

            self.ssh.upload_file(local_temp_path, remote_path)

            # Clean up local file
            import os

            if os.path.exists(local_temp_path):
                os.remove(local_temp_path)

            # 2. Apply config
            # -p load settings from the file
            apply_cmd = f"sudo sysctl -p {remote_path}"
            # exec returns ExecResult(rc, stdout)
            # Use strict timeout (10s) to detect system crash/hang immediately
            result = self.ssh.exec(apply_cmd, sudo=True, timeout=10.0)

            if result.rc != 0:
                self.logger.error(f"Failed to apply sysctl params: {result.stdout}")
                return False

            return True
        except TimeoutError:
            self.logger.error("Timeout applying parameters - Network likely down")
            raise  # Re-raise to let Env handle crash
        except Exception as e:
            self.logger.error(f"Exception applying params: {e}")
            return False

    def reset_env(self):
        """
        Reset environment.
        User suggested: sudo sysctl --system --load=/dev/null (Note: standard is --system)
        We will try 'sudo sysctl --system' which reloads all config files.
        """
        try:
            # Reloading system configuration
            # This discards runtime changes not present in config files.
            cmd = "sudo sysctl --system"
            # Reset should be fast, 10s timeout
            result = self.ssh.exec(cmd, sudo=True, timeout=10.0)

            if result.rc != 0:
                self.logger.warning(
                    f"Warning during reset: {result.stdout}"
                )  # Warning implies we continue
            return True
        except TimeoutError:
            self.logger.error("Timeout resetting env")
            raise
        except Exception as e:
            self.logger.error(f"Exception resetting env: {e}")
            return False
