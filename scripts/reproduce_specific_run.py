import sys
import json
import time
from pathlib import Path


from kernel_tuner.remote.loadconfig import load_remote_config, resolve_remote_settings
from kernel_tuner.remote.ssh_manager import SSHManager
from kernel_tuner.actuators.grub_controller import GrubController
from kernel_tuner.core.evaluation.benchmark import ApacheBenchmark

TARGET_TIMESTAMP = "2026-01-07T01:07:05.358419"
HISTORY_FILE = Path(__file__).parent / "tuning_history.jsonl"


def find_config(timestamp):
    if not HISTORY_FILE.exists():
        print(f"History file not found: {HISTORY_FILE}")
        return None

    with open(HISTORY_FILE, "r") as f:
        for line in f:
            try:
                data = json.loads(line)
                if data.get("timestamp") == timestamp:
                    return data
            except json.JSONDecodeError:
                continue
    return None


def main():
    print(f"=== Reproducing Run: {TARGET_TIMESTAMP} ===")

    # 1. Find the configuration
    record = find_config(TARGET_TIMESTAMP)
    if not record:
        print("Error: Could not find the specified record in history.")
        return

    print(f"Found record with score: {record['score']}")
    params = record["params"]

    # Filter out invalid placeholder parameters that cause GRUB syntax errors
    # Also filter out dangerous parameters that can make the system unbootable or unreachable
    sanitized_params = {}

    # List of keys known to cause boot failures or network unreachability
    dangerous_keys = [
        "console",  # Can break serial/tty output
        "earlycon",  # Can break early boot output
        "lockdown",  # Can prevent module loading/capabilities
        "cgroup_no_v1",  # Can break systemd/init
        "mem",  # Can restrict memory too much
    ]

    for k, v in params.items():
        if k in dangerous_keys:
            print(f"Skipping dangerous parameter: {k}={v}")
            continue

        if isinstance(v, str):
            if "<" in v or ">" in v or v == "STRING" or v == "...":
                print(f"Skipping invalid parameter: {k}={v}")
                continue
        sanitized_params[k] = v
    params = sanitized_params

    # 2. Load Remote Config
    cfg = load_remote_config()
    if not cfg:
        print("Error: Could not load remote config.")
        return

    try:
        settings = resolve_remote_settings(cfg)
    except ValueError as e:
        print(f"Configuration error: {e}")
        return

    # 3. Connect to Remote
    ssh = SSHManager(
        host=settings.host,
        port=settings.port,
        username=settings.username,
        password=settings.password,
        key_filename=settings.key_filename,
    )

    try:
        print(f"Connecting to {settings.username}@{settings.host}...")
        ssh.connect()

        # 4. Apply Configuration & Reboot
        controller = GrubController(ssh)
        print("Applying parameters temporarily via kexec (Safe Mode)...")
        # Use the updated kexec method for safer testing
        controller.apply_via_kexec(params)

        print("Reconnected. Verifying /proc/cmdline...")
        res = ssh.exec("cat /proc/cmdline")
        cmdline = res.stdout.strip()
        print(f"Current Kernel Args: {cmdline}")

        # Verify if our params are present (simple check)
        for k, v in params.items():
            # Check key existence
            if k not in cmdline:
                print(f"WARNING: Parameter '{k}' seems missing from cmdline!")

        print(
            "\nWaiting 60 seconds for system to settle and background services to calm down..."
        )
        time.sleep(60)

        # 5. Run Benchmark (Multiple times)
        print("\nRunning benchmark (3 iterations)...")
        bench = ApacheBenchmark(ssh)

        scores = []
        for i in range(3):
            print(f"\n--- Run {i+1}/3 ---")
            score = bench.run()
            scores.append(score)
            print(f"Score: {score}")
            time.sleep(5)  # Short cooldown between runs

        best_score = max(scores)

        print(f"\nOriginal Score: {record['score']}")
        print(f"Reproduction Best Score: {best_score}")
        print(f"All runs: {scores}")

        diff = best_score - record["score"]
        percent = (diff / record["score"]) * 100
        print(f"Difference: {diff:.2f} ({percent:.2f}%)")

    except Exception as e:
        print(f"An error occurred: {e}")


if __name__ == "__main__":
    main()
