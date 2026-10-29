"""Label distribution of data/labels/functions_test.csv (issue #11): are some functions too rare to evaluate?

Run from the repo root after labelling: python models/functions/label_stats.py
"""

import sys
from pathlib import Path

import pandas as pd
import yaml

ROOT = Path(__file__).resolve().parents[2]
SHEET = ROOT / "data" / "labels" / "functions_test.csv"
FUNCTIONS = ROOT / "data" / "taxonomy" / "functions.yaml"
TOO_RARE = 10  # fewer test examples than this gives a very noisy per-label F1


def main():
    valid = {f["id"] for f in yaml.safe_load(FUNCTIONS.read_text(encoding="utf-8"))["functions"]}
    sheet = pd.read_csv(SHEET)
    labelled = sheet.dropna(subset=["functions"])
    labels = labelled.functions.str.split("|").explode().str.strip()
    unknown = sorted(set(labels) - valid)
    if unknown:
        sys.exit(f"Unknown labels {unknown}: use ids from functions.yaml, separated by '|'")
    print(f"{len(labelled)}/{len(sheet)} rows labelled, {labels.size / max(len(labelled), 1):.2f} labels per row\n")
    counts = labels.value_counts().reindex(sorted(valid), fill_value=0).sort_values(ascending=False)
    for label, n in counts.items():
        print(f"{label:20} {n:4}{'   <- too rare' if n < TOO_RARE else ''}")
    checked = labelled.dropna(subset=["suggested"])
    if len(checked):
        kept = sum(s in f.split("|") for s, f in zip(checked.suggested, checked.functions))
        print(f"\nE-number suggestions kept by the labeller: {kept}/{len(checked)}")


if __name__ == "__main__":
    main()
