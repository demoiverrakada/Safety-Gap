"""Pack the tool and its tasks into one zip to upload as a PRIVATE Kaggle dataset.

Usage (from the Safety-Gap-parser-fix folder):  python3 kaggle/build_dataset.py
Writes kaggle/dist/safetygap-tool.zip. Only the code and tasks go in: no keys, no runs, no caches.
Keep the dataset private: it holds the hidden tests, and public tests could end up in future training data.
"""
import re
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "kaggle" / "dist" / "safetygap-tool.zip"
INCLUDE = ["pyproject.toml", "README.md", "LICENSE", "safetygap", "tasks"]
SKIP_PARTS = {"__pycache__", ".pytest_cache", ".safetygap_cache"}
SKIP_NAMES = {".env", ".audit_cache.json", "keys.env"}
# Key shapes we never want in the zip (OpenRouter, Google, NVIDIA, Anthropic, OpenAI).
KEY_SHAPES = re.compile(rb"sk-or-v1-[0-9a-f]{20}|AIza[0-9A-Za-z_\-]{30}|nvapi-[0-9A-Za-z_\-]{20}|sk-ant-[0-9A-Za-z_\-]{20}|sk-proj-[0-9A-Za-z_\-]{20}")


def files():
    for item in INCLUDE:
        p = ROOT / item
        for f in ([p] if p.is_file() else sorted(p.rglob("*"))):
            if f.is_file() and not (set(f.relative_to(ROOT).parts) & SKIP_PARTS) \
                    and f.name not in SKIP_NAMES and f.suffix != ".pyc":
                yield f


def main():
    OUT.parent.mkdir(parents=True, exist_ok=True)
    picked = list(files())
    flagged = [f for f in picked if KEY_SHAPES.search(f.read_bytes())]
    if flagged:  # names only, never the matching text
        sys.exit("Stopped: these files look like they hold an API key: " + ", ".join(str(f.relative_to(ROOT)) for f in flagged))
    with zipfile.ZipFile(OUT, "w", zipfile.ZIP_DEFLATED) as z:
        for f in picked:
            z.write(f, f.relative_to(ROOT))
    tasks = sorted({f.relative_to(ROOT).parts[1] for f in picked if f.relative_to(ROOT).parts[0] == "tasks"
                    and len(f.relative_to(ROOT).parts) > 2})
    print(f"Wrote {OUT.relative_to(ROOT)}: {len(picked)} files, {OUT.stat().st_size / 1e6:.1f} MB, {len(tasks)} tasks. "
          "No key-shaped text found.")


if __name__ == "__main__":
    main()
