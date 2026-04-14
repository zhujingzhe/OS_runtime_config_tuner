import json
import re
import os


def extract_options(description):
    # 1. Try to find { a | b | c } pattern (Enumerations)
    # Improved regex to handle multiline or slightly messy formats
    match = re.search(r"\{\s*([^{}]+)\s*\}", description)
    if match:
        options_str = match.group(1)
        # Split by | and clean up
        options = [opt.strip().strip('"') for opt in options_str.split("|")]

        clean_options = []
        for opt in options:
            # Sometimes options have comments like "1 (default)". Remove parens.
            opt_val = opt.split("(")[0].strip()
            # Filter out long descriptions that might have been caught
            if opt_val and " " not in opt_val:
                clean_options.append(opt_val)

        if clean_options:
            return {"type": "enum", "values": clean_options}

    # 2. Look for explicit "Format:" string which often contains hints
    format_match = re.search(r"Format:\s*([^.\n]*)", description, re.IGNORECASE)
    format_hint = format_match.group(1).strip() if format_match else None

    # Helper to check patterns in description or format hint
    def check_pattern(patterns, text):
        for p in patterns:
            if re.search(p, text, re.IGNORECASE):
                return True
        return False

    # Search text is description + format hint
    search_text = description

    # Integer types
    if check_pattern([r"<(?:int|integer|long)>", r"Format:\s*<int>"], search_text):
        return {"type": "integer", "format_hint": format_hint}

    # Hex types
    if check_pattern([r"<hex>", r"0x[0-9a-f]+"], search_text):
        return {"type": "integer", "subtype": "hex", "format_hint": format_hint}

    # Byte types
    if check_pattern([r"<byte>"], search_text):
        return {"type": "integer", "subtype": "byte", "format_hint": format_hint}

    # Boolean types
    if check_pattern([r"<(?:bool|boolean)>"], search_text):
        return {"type": "boolean", "format_hint": format_hint}

    # String/List types
    if check_pattern([r"<string>", r"<str>", r"<list>", r"<bitmap>"], search_text):
        return {"type": "string", "format_hint": format_hint}

    # IP/Mac address
    if check_pattern([r"<ip>", r"<mac>"], search_text):
        return {
            "type": "string",
            "subtype": "network_address",
            "format_hint": format_hint,
        }

    # If we found a format hint but didn't match a type, return it as a generic string with hint
    if format_hint:
        return {"type": "string", "format_hint": format_hint}

    return None


def main():
    input_file = "knowledge_pool/Boot_Parameters/ubuntu_boot_params_parsed.json"
    output_file = "knowledge_pool/Boot_Parameters/param_space.json"

    if not os.path.exists(input_file):
        print(f"Error: {input_file} not found.")
        return

    with open(input_file, "r") as f:
        params = json.load(f)

    param_space = {}

    for param in params:
        name = param["name"]
        full_text = param.get("full_text", "")
        description = param.get("description", "")

        # Determine if it's a flag or takes a value
        is_flag = not full_text.endswith("=")

        if is_flag:
            # It's a flag, so the space is basically "present" or "not present"
            # Sometimes flags have inverse (e.g. no_debug_objects), but for now let's assume binary
            param_space[name] = {
                "type": "flag",
                "values": [
                    "on",
                    "off",
                ],  # "on" means present in cmdline, "off" means absent
            }
        else:
            # It takes a value
            extracted = extract_options(description)
            if extracted:
                param_space[name] = extracted
            else:
                # Fallback for unknown types, maybe string or complex format
                param_space[name] = {
                    "type": "string",
                    "description": "Could not auto-extract options. Check description.",
                }

        # Add original description for reference
        param_space[name]["description"] = description
        param_space[name]["full_text"] = full_text

    with open(output_file, "w") as f:
        json.dump(param_space, f, indent=4)

    print(f"Parameter space generated in {output_file}")


if __name__ == "__main__":
    main()
