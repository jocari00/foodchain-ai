"""Build the blind hand-check sheet for the substitute finder (precision@5, model-eval skill).

Samples 30 exposed products (10 cocoa, 5 each for coffee, sugar, wheat, sunflower oil), takes the top 5 of
each method (ours and both baselines), and writes:
- data/labels/substitutes_check.csv    the sheet a PERSON fills in: `sensible` = 1 if you would accept the
                                       candidate instead of the product (same use, similar product), else 0.
                                       Shuffled, and the method is hidden, so the check is blind.
- models/substitutes/check_key.csv     which method proposed which candidate (do not look at it while labelling)

Then: python models/substitutes/evaluate.py
Run from the repo root (needs the product and exposure tables): python models/substitutes/make_check_sheet.py
"""

import random
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from api import products  # noqa: E402
from models.substitutes import finder  # noqa: E402

SHEET = ROOT / "data" / "labels" / "substitutes_check.csv"
KEY = Path(__file__).resolve().parent / "check_key.csv"
PER_COMMODITY = {"cocoa": 10, "coffee": 5, "sugar": 5, "wheat": 5, "sunflower_oil": 5}
MIN_EXPOSURE = 10.0
SEED = 35


def main():
    if SHEET.exists() and pd.read_csv(SHEET)["sensible"].notna().any():
        sys.exit(f"{SHEET} already has labels: delete it first if you really want a new sample.")
    con = products.cursor()
    rng = random.Random(SEED)
    sheet, key = [], []
    for commodity, n in PER_COMMODITY.items():
        codes = [c for (c,) in con.execute(
            "SELECT code FROM exposure WHERE commodity = $c AND exposure_pct >= $m ORDER BY code",
            {"c": commodity, "m": MIN_EXPOSURE}).fetchall()]
        rng.shuffle(codes)
        taken = 0
        for code in codes:
            results = {m: finder.find(con, code, commodity, 5, m, seed=SEED) for m in finder.METHODS}
            if not results["ours"]["substitutes"]:
                continue  # nothing to judge: no clearly less-exposed product in its category
            product = con.execute("SELECT name, brands FROM products WHERE code = $c", {"c": code}).fetchone()
            seen = {}
            for method, result in results.items():
                for rank, s in enumerate(result["substitutes"], 1):
                    key.append({"product_code": code, "commodity": commodity, "candidate_code": s["code"],
                                "method": method, "rank": rank, "exposure_drop_pp": s["exposure_drop_pp"]})
                    seen.setdefault(s["code"], s)
            rows = [{"product_code": code, "product_name": product[0], "product_brand": product[1],
                     "commodity": commodity, "category": results["ours"]["category"],
                     "candidate_code": c, "candidate_name": s["name"], "candidate_brand": s["brands"],
                     "sensible": None, "notes": None} for c, s in seen.items()]
            rng.shuffle(rows)
            sheet += rows
            taken += 1
            if taken == n:
                break
        print(f"{commodity}: {taken} products")

    SHEET.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(sheet).to_csv(SHEET, index=False, encoding="utf-8")
    pd.DataFrame(key).to_csv(KEY, index=False, encoding="utf-8")
    print(f"Wrote {SHEET} ({len(sheet)} rows to check) and {KEY}")


if __name__ == "__main__":
    main()
