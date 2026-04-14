import urllib.request
import json
import sys
import os
import re
from html.parser import HTMLParser

URL = "https://www.kernel.org/doc/html/latest/admin-guide/kernel-parameters.html"
OUTPUT_FILE = "knowledge_pool/reference_docs/kernel_parameters_raw.json"


class TextExtractor(HTMLParser):
    def __init__(self):
        super().__init__()
        self.lines = []
        self.current_line = ""

    def handle_data(self, data):
        # We want to preserve newlines if they are significant in <pre>
        # But HTMLParser gives data in chunks.
        # If it's inside <pre>, newlines are real.
        # If it's normal HTML, newlines are whitespace.

        # For this specific doc, it seems to be a big pre block or similar.
        # Let's just split by newline and append.

        parts = data.split("\n")
        for part in parts:
            if part.strip():
                self.lines.append(part)


def parse_text_lines(lines):
    parameters = []
    current_param = None

    # Regex for parameter definition
    # Looks like: "   name=   [TAGS] Description"
    # or "   name    [TAGS] Description"
    # Key features:
    # 1. Starts with whitespace (indentation)
    # 2. Name (no spaces)
    # 3. Optional =
    # 4. Optional [TAGS]
    # 5. Description

    # But description lines also start with whitespace.
    # How to distinguish?
    # Parameter lines usually have the name at a specific indentation level?
    # Or maybe the name is the first word.

    # Let's look at the grep output:
    #         hashdist=       [KNL,NUMA] ...
    #                         are distributed ...

    # It seems parameter lines start with a name, description lines start with text that is NOT a parameter name?
    # That's ambiguous.

    # However, "hashdist=" has an equals sign.
    # "hd=" has equals.
    # "hest_disable" does not.

    # Let's assume a line is a parameter if:
    # 1. It starts with whitespace.
    # 2. The first token is "word" or "word=".
    # 3. If it doesn't have "=", it might be hard.
    # 4. But usually description lines are continuations.

    # Let's try a heuristic:
    # If a line starts with `\t` or 8 spaces, and the first word looks like a param.

    param_regex = re.compile(
        r"^\s+([a-zA-Z0-9_.-]+(?:=[a-zA-Z0-9_.-]*)?)\s+(?:(\[[A-Z0-9,_ -]+\])\s+)?(.*)$"
    )

    for line in lines:
        # Skip empty
        if not line.strip():
            continue

        match = param_regex.match(line)
        if match:
            name_part = match.group(1)
            tags_part = match.group(2)
            desc_part = match.group(3)

            # Heuristic to filter out description lines that look like params
            # e.g. "are distributed..." -> "are" looks like a param name?
            # Real params usually have "=" or tags, or are "known" words.
            # Also, description lines usually start with lowercase? Params too.

            # Strong signal: "=" or "[TAGS]"
            is_new_param = False
            if "=" in name_part:
                is_new_param = True
            elif tags_part:
                is_new_param = True
            elif name_part.isupper():  # e.g. BOOT
                is_new_param = False  # Usually a header or note
            elif len(name_part) > 2 and name_part[0].isalpha():
                # Weak signal. "hashdist" vs "are"
                # Maybe check indentation depth?
                # But we stripped indentation in handle_data? No, we split by newline.
                pass

            if is_new_param:
                if current_param:
                    parameters.append(current_param)

                tags = []
                if tags_part:
                    tags = [t.strip() for t in tags_part.strip("[]").split(",")]

                # Clean name
                clean_name = name_part.rstrip("=")

                current_param = {
                    "parameter": clean_name,
                    "tags": tags,
                    "description": desc_part or "",
                }
                continue

        # If not a new param, append to description
        if current_param:
            current_param["description"] += " " + line.strip()

    if current_param:
        parameters.append(current_param)

    return parameters


def fetch_and_parse():
    print(f"Fetching {URL}...")
    try:
        with urllib.request.urlopen(URL) as response:
            html_content = response.read().decode("utf-8")
    except Exception as e:
        print(f"Error fetching URL: {e}")
        sys.exit(1)

    print("Extracting text...")
    parser = TextExtractor()
    parser.feed(html_content)

    print(f"Extracted {len(parser.lines)} lines.")

    # Debug: print first few lines
    # for i in range(min(20, len(parser.lines))):
    #     print(f"Line {i}: {parser.lines[i]}")

    parameters = parse_text_lines(parser.lines)

    # Filter junk
    parameters = [p for p in parameters if len(p["parameter"]) < 50]

    # Ensure directory exists
    os.makedirs(os.path.dirname(OUTPUT_FILE), exist_ok=True)

    with open(OUTPUT_FILE, "w") as f:
        json.dump(parameters, f, indent=2)

    print(f"Saved {len(parameters)} parameters to {OUTPUT_FILE}")


if __name__ == "__main__":
    fetch_and_parse()
