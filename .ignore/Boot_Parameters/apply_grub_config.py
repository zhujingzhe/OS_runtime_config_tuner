import os
import sys
import shutil
import subprocess
from generate_cmdline import generate_cmdline_string

# Define your desired configuration here
# For flags (like quiet, splash), use None if they are not in the param_space or you want to force them as flags.
# For parameters with values, use the string value.
MY_CONFIG = {
    "quiet": None,
    "splash": None,
    "mitigations": "off",
    "slub_debug": "-",
    "page_poison": "off",
    "page_owner": "off",
    "audit": "0",
    "psi": "0",
    "cgroup_disable": "memory",
    "intel_idle.max_cstate": "0",
    "randomize_kstack_offset": "off",
    "kfence.sample_interval": "0",
    "rcu_nocbs": "0-31",
}

GRUB_FILE = "/etc/default/grub"
BACKUP_FILE = "/etc/default/grub.bak"


def update_grub_config():
    # 1. Generate the command line string
    cmdline_value = generate_cmdline_string(MY_CONFIG)
    new_line = f'GRUB_CMDLINE_LINUX_DEFAULT="{cmdline_value}"'
    print(f"Generated configuration: {new_line}")

    # Check if we have write access to /etc/default/grub
    if not os.access(GRUB_FILE, os.W_OK):
        print(f"Error: Cannot write to {GRUB_FILE}. Please run this script with sudo.")
        return

    # 2. Backup existing file
    if not os.path.exists(BACKUP_FILE):
        shutil.copy(GRUB_FILE, BACKUP_FILE)
        print(f"Backed up {GRUB_FILE} to {BACKUP_FILE}")

    # 3. Read and replace
    with open(GRUB_FILE, "r") as f:
        lines = f.readlines()

    new_lines = []
    replaced = False
    for line in lines:
        if line.strip().startswith("GRUB_CMDLINE_LINUX_DEFAULT="):
            new_lines.append(new_line + "\n")
            replaced = True
        else:
            new_lines.append(line)

    if not replaced:
        # If line didn't exist, append it
        new_lines.append(new_line + "\n")

    # 4. Write back
    with open(GRUB_FILE, "w") as f:
        f.writelines(new_lines)
    print(f"Updated {GRUB_FILE}")

    # 5. Update grub
    print("Running update-grub...")
    try:
        subprocess.run(["update-grub"], check=True)
        print("Successfully updated GRUB configuration.")
    except subprocess.CalledProcessError as e:
        print(f"Error running update-grub: {e}")
    except FileNotFoundError:
        # On some distros it might be grub2-mkconfig
        print("update-grub not found. Trying grub2-mkconfig...")
        try:
            subprocess.run(["grub2-mkconfig", "-o", "/boot/grub/grub.cfg"], check=True)
            print("Successfully updated GRUB configuration.")
        except Exception as e2:
            print(f"Error updating grub: {e2}")


if __name__ == "__main__":
    update_grub_config()
