import json
import os


def main():
    input_file = "knowledge_pool/Boot_Parameters/ubuntu_boot_params_parsed.json"
    output_flags = "knowledge_pool/Boot_Parameters/params_flags.json"
    output_values = "knowledge_pool/Boot_Parameters/params_values.json"

    if not os.path.exists(input_file):
        print(f"Error: {input_file} not found.")
        return

    with open(input_file, "r") as f:
        params = json.load(f)

    flags_list = []
    values_list = []

    for param in params:
        full_text = param.get("full_text", "").strip()

        # Check if it ends with '='
        if full_text.endswith("="):
            values_list.append(param)
        else:
            flags_list.append(param)

    # Save Flags
    with open(output_flags, "w") as f:
        json.dump(flags_list, f, indent=4)
    print(f"Flags saved to {output_flags} (Count: {len(flags_list)})")

    # Save Values
    with open(output_values, "w") as f:
        json.dump(values_list, f, indent=4)
    print(f"Values saved to {output_values} (Count: {len(values_list)})")


if __name__ == "__main__":
    main()
