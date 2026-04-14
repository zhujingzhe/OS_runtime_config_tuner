import json
import random
import os

PARAM_SPACE_FILE = "knowledge_pool/Boot_Parameters/param_space.json"


def load_param_space():
    if not os.path.exists(PARAM_SPACE_FILE):
        raise FileNotFoundError(
            f"{PARAM_SPACE_FILE} not found. Run extract_param_space.py first."
        )
    with open(PARAM_SPACE_FILE, "r") as f:
        return json.load(f)


def generate_cmdline_string(config):
    """
    Generates the kernel command line string from a configuration dictionary.
    config: dict { "param_name": "value" }
    """
    param_space = load_param_space()
    cmdline_parts = []

    for name, value in config.items():
        if name not in param_space:
            # If not in space, assume simple key=value or key if value is empty
            if value is None or value == "":
                cmdline_parts.append(name)
            else:
                cmdline_parts.append(f"{name}={value}")
            continue

        param_info = param_space[name]
        p_type = param_info.get("type")

        if p_type == "flag":
            # For flags, 'on' means present, 'off' means absent
            if str(value).lower() in ["on", "true", "1", "yes"]:
                cmdline_parts.append(name)
            # If off, do nothing
        else:
            # For boolean, integer, enum, string, we append name=value
            # Ensure value is string
            cmdline_parts.append(f"{name}={value}")

    return " ".join(cmdline_parts)


def sample_random_config(param_space, num_params=5):
    """
    Generates a random configuration for testing purposes.
    """
    config = {}
    keys = list(param_space.keys())
    selected_keys = random.sample(keys, min(num_params, len(keys)))

    for key in selected_keys:
        info = param_space[key]
        p_type = info.get("type")

        if p_type == "enum":
            config[key] = random.choice(info["values"])
        elif p_type == "boolean":
            config[key] = random.choice(["on", "off"])
        elif p_type == "flag":
            config[key] = random.choice(["on", "off"])
        elif p_type == "integer":
            config[key] = "0"  # Placeholder
        else:
            config[key] = "default"  # Placeholder

    return config


if __name__ == "__main__":
    # Example usage
    try:
        space = load_param_space()

        # 1. Generate a random config
        print("--- Random Configuration Example ---")
        random_config = sample_random_config(space, num_params=5)
        print("Config:", json.dumps(random_config, indent=2))
        cmdline = generate_cmdline_string(random_config)
        print(f'GRUB_CMDLINE_LINUX_DEFAULT="{cmdline}"')
        print()

        # 2. Generate the specific example from user request
        print("--- User Request Example ---")
        user_config = {
            "quiet": "on",  # Assuming quiet is a flag
            "splash": "on",  # Assuming splash is a flag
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
        # Note: 'quiet' and 'splash' might not be in our parsed json if they weren't in the input file.
        # But the function handles unknown params gracefully.

        cmdline_user = generate_cmdline_string(user_config)
        print(f'GRUB_CMDLINE_LINUX_DEFAULT="{cmdline_user}"')

    except Exception as e:
        print(f"Error: {e}")
