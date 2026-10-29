"""Agreement between the two people who labelled the same 50 test rows (issue #6).

Reads data/labels/linker_test.csv: rows with double_label = 1 must have both `commodity` and `commodity_2`.
Prints raw agreement and Cohen's kappa (agreement corrected for chance) and lists the disagreements, which
the two labellers should discuss and settle in `commodity` (the column the evaluation uses).

Run from the repo root: python models/linker/agreement.py
"""

import sys
from pathlib import Path

import pandas as pd

SHEET = Path(__file__).resolve().parents[2] / "data" / "labels" / "linker_test.csv"
VALID = {"cocoa", "coffee", "sugar", "wheat", "sunflower_oil", "none"}


def cohen_kappa(a: pd.Series, b: pd.Series) -> float:
    observed = (a == b).mean()
    expected = sum(a.eq(c).mean() * b.eq(c).mean() for c in set(a) | set(b))
    return 1.0 if expected == 1 else (observed - expected) / (1 - expected)


def main():
    sheet = pd.read_csv(SHEET)
    labels = pd.concat([sheet.commodity, sheet.commodity_2]).dropna().str.strip()
    if not set(labels) <= VALID:
        sys.exit(f"Unknown labels: {sorted(set(labels) - VALID)}. Use one of {sorted(VALID)}.")
    double = sheet[sheet.double_label == 1]
    done = double.dropna(subset=["commodity", "commodity_2"])
    if len(done) < len(double):
        sys.exit(f"{len(double) - len(done)} of the {len(double)} double-labelled rows still need both labels.")
    a, b = done.commodity.str.strip(), done.commodity_2.str.strip()
    print(f"{len(done)} rows labelled twice: agreement {(a == b).mean():.0%}, Cohen's kappa {cohen_kappa(a, b):.2f}")
    disagreements = done[a != b][["text", "commodity", "commodity_2"]]
    if len(disagreements):
        print("\nDisagreements (settle them and keep the final answer in `commodity`):")
        print(disagreements.to_string(index=False))


if __name__ == "__main__":
    main()
