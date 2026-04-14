import urllib.request
import sys

URL = "https://www.kernel.org/doc/html/latest/admin-guide/kernel-parameters.html"
DEBUG_FILE = "debug_kernel_params.html"


def fetch_debug():
    print(f"Fetching {URL}...")
    try:
        with urllib.request.urlopen(URL) as response:
            html_content = response.read().decode("utf-8")
            with open(DEBUG_FILE, "w") as f:
                f.write(html_content)
            print(f"Saved HTML to {DEBUG_FILE}")
    except Exception as e:
        print(f"Error: {e}")


if __name__ == "__main__":
    fetch_debug()
