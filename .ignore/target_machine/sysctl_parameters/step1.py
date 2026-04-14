import sys
import json
import os
from pathlib import Path

# === Path Configuration ===
# Current file: runtime_config/turningpool/target_machine/sysctl_parameters/step1.py
# Target root: runtime_config
project_root = Path(__file__).resolve().parents[3]
sys.path.append(str(project_root))

try:
    from tools.remote.loadconfig import load_remote_config, resolve_remote_settings
    from tools.remote.ssh_manager import SSHManager
except ImportError as e:
    print(f"Import Error: {e}")
    print("Please ensure you are running this from a valid project structure.")
    sys.exit(1)

OUTPUT_FILE = Path(__file__).parent / "sysctl_params_writable.json"

# === Remote Payload Script ===
# This script is executed on the target machine.
# Instead of using `sysctl -a`, we walk `/proc/sys` to check file permissions explicitly.
REMOTE_PAYLOAD = r"""
import os
import json
import re
import sys

def get_writable_sysctl_params():
    proc_base = "/proc/sys"
    result_list = []
    
    # sys.stderr.write(f"Scanning {proc_base}...\n")
    
    # Walk through /proc/sys
    for root, dirs, files in os.walk(proc_base):
        for file in files:
            full_path = os.path.join(root, file)
            
            # 1. Permission Check (Writability)
            # os.access(path, os.W_OK) returns True if the effective UID/GID allows writing.
            # Since we run with sudo, this effectively checks if root can write to it.
            if not os.access(full_path, os.W_OK):
                continue
                
            # 2. Key Generation
            # Convert /proc/sys/net/ipv4/ip_forward -> net.ipv4.ip_forward
            rel_path = os.path.relpath(full_path, proc_base)
            sysctl_key = rel_path.replace("/", ".")
            
            # 3. Read Value
            try:
                # Some system files map to hardware registers and might block or err on read.
                # Just ignore them if we can't read quickly.
                with open(full_path, 'r', encoding='utf-8', errors='ignore') as f:
                    value = f.read().strip()
                    # Normalize whitespace (replace tabs/newlines with space)
                    value = re.sub(r'\s+', ' ', value)
            except Exception:
                # If we cannot read it, we cannot tune it safely or know its state. Skip.
                continue

            # 4. Simple Type Inference (for preliminary context)
            val_type = "string"
            if value.isdigit() or (value.startswith('-') and value[1:].isdigit()):
                val_type = "int"
            elif re.match(r'^[\d\s]+$', value):
                 # Space separated integers "0 1 2"
                 val_type = "int_list"

            result_list.append({
                "name": sysctl_key,
                "value": value,
                "path": full_path,
                "type_inferred": val_type
            })
            
    return result_list

if __name__ == "__main__":
    try:
        data = get_writable_sysctl_params()
        print("<<<JSON_START>>>")
        print(json.dumps(data, indent=2))
        print("<<<JSON_END>>>")
    except Exception as e:
        err = {"fatal_error": str(e)}
        print("<<<JSON_START>>>")
        print(json.dumps(err))
        print("<<<JSON_END>>>")
"""


def main():
    print("=== Remote Writable Sysctl Scanner ===")

    # 1. Load Remote Configuration
    try:
        cfg = load_remote_config()
        settings = resolve_remote_settings(cfg)
    except Exception as e:
        print(f"Configuration Load Error: {e}")
        return

    # 2. Initialize SSH
    ssh = SSHManager(
        host=settings.host,
        port=settings.port,
        username=settings.username,
        password=settings.password,
        key_filename=settings.key_filename,
    )

    local_temp = Path("temp_sysctl_payload.py")
    remote_temp = "/tmp/scan_sysctl_writable.py"

    try:
        print(f"Connecting to {settings.username}@{settings.host}...")
        ssh.connect()

        # 3. Upload Payload
        print("Uploading scanning payload...")
        with open(local_temp, "w", encoding="utf-8") as f:
            f.write(REMOTE_PAYLOAD)

        ssh.upload_file(str(local_temp), remote_temp)

        # 4. Execute Remote Scan
        print(
            "Scanning /proc/sys for writable parameters (this may take a few seconds)..."
        )
        # Run with sudo to ensure we see root-writable files correctly
        res = ssh.exec(f"sudo python3 {remote_temp}", sudo=True)

        if res.rc != 0:
            print(f"Remote scan failed (Exit Code {res.rc}):")
            print(res.stderr)
            return

        # 5. Parse Output
        raw = res.stdout
        mark_s = "<<<JSON_START>>>"
        mark_e = "<<<JSON_END>>>"

        start = raw.find(mark_s)
        end = raw.find(mark_e)

        if start == -1 or end == -1:
            print("Failed to find JSON markers in remote output.")
            print("Raw Output Head:")
            print(raw[:500])
            return

        json_content = raw[start + len(mark_s) : end].strip()
        data = json.loads(json_content)

        if isinstance(data, dict) and "fatal_error" in data:
            print(f"Remote script error: {data['fatal_error']}")
            return

        print(f"Scan complete. Found {len(data)} tunable (writable) parameters.")

        # 6. Save JSON
        if not OUTPUT_FILE.parent.exists():
            OUTPUT_FILE.parent.mkdir(parents=True, exist_ok=True)

        with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)

        print(f"Result saved to: {OUTPUT_FILE}")

    except Exception as e:
        print(f"Execution Error: {e}")
    finally:
        # Cleanup
        if local_temp.exists():
            local_temp.unlink()
        try:
            if ssh.client:  # Check if connected
                ssh.exec(f"sudo rm {remote_temp}", sudo=True)
                ssh.close()
        except:
            pass


if __name__ == "__main__":
    main()
