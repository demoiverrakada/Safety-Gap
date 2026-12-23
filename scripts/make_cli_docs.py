"""Write docs/CLI.md from the command-line parser, so the reference never drifts from the code."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from safetygap.cli import reference_md  # noqa: E402

out = Path(__file__).resolve().parent.parent / "docs" / "CLI.md"
out.write_text(reference_md(), encoding="utf-8")
print(f"Wrote {out}")
