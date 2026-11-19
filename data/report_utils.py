"""Shared helper: each report script owns one section of docs/DATA_REPORT.md."""

import os
from pathlib import Path

REPORT = Path("docs/DATA_REPORT.md")


def write_section(name: str, markdown: str):
    """Replace the section between <!-- name:start --> and <!-- name:end -->, or append it."""
    if os.getenv("WRITE_REPORT", "1") == "0":  # e.g. on Lambda (read-only filesystem)
        return
    start, end = f"<!-- {name}:start -->", f"<!-- {name}:end -->"
    block = f"{start}\n{markdown.strip()}\n{end}"

    text = REPORT.read_text(encoding="utf-8") if REPORT.exists() else "# Data report\n"
    if start in text and end in text:
        before = text.split(start)[0]
        after = text.split(end)[1]
        text = before + block + after
    else:
        text = text.rstrip() + "\n\n" + block + "\n"
    REPORT.write_text(text, encoding="utf-8")
