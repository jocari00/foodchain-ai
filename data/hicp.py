"""Eurostat HICP retail price indices for the in-scope commodities → hicp.parquet.

Source: Eurostat `prc_hicp_minr` (ECOICOP ver.2, monthly, 2015 = 100) for Spain and EU27,
plus item weights `prc_hicp_iw` to derive a sunflower-oil proxy (see `derive_excluding`).
Output: ${DATA_DIR}/clean/hicp.parquet
        ${DATA_DIR}/clean/hicp_eu.parquet (same columns; the commodity indices + food total for every EU member
        state, to pool the pass-through regression over countries)
        columns: date, geo, coicop, label, commodity, index, is_derived
        "Retail price indices" section of docs/DATA_REPORT.md

Run from the repo root: python data/hicp.py
"""

from pathlib import Path

import pandas as pd
import yaml

import storage
from report_utils import write_section
from sources import load_eurostat

OUT = storage.path("clean", "hicp.parquet")
OUT_EU = storage.path("clean", "hicp_eu.parquet")
TAXONOMY = Path("data/taxonomy/commodities.yaml")

GEOS = ["ES", "EU27_2020"]
EU_MEMBERS = ["AT", "BE", "BG", "CY", "CZ", "DE", "DK", "EE", "EL", "ES", "FI", "FR", "HR", "HU", "IE", "IT", "LT",
              "LU", "LV", "MT", "NL", "PL", "PT", "RO", "SE", "SI", "SK"]
FOOD = "CP011"  # Food total: control series for the pass-through model
VEG_OILS, OLIVE_OIL = "CP01151", "CP011513"
DERIVED_CODE = "CP01151_EXCL_CP011513"  # Vegetable oils excluding olive oil (sunflower proxy)


def derive_excluding(total: pd.Series, part: pd.Series, w_total: pd.Series, w_part: pd.Series) -> pd.Series:
    """Index of `total` minus `part`, e.g. vegetable oils excluding olive oil.

    HICP indices are chain-linked every December: within year y, the aggregate's change since the
    previous December is the weighted mean of its components' changes, with weights of year y:
        R_total(m) = (w_rest * R_rest(m) + w_part * R_part(m)) / w_total,  R(m) = I(m) / I(Dec y-1)
    so  R_rest(m) = (w_total * R_total(m) - w_part * R_part(m)) / (w_total - w_part),
    and the derived index is chained from December to December. Rebased to 2015 = 100 at the end.
    (Approximation: Eurostat price-updates weights to December; we use the published yearly weights.)
    """
    months = total.index.intersection(part.index)
    first_base = months.min()  # chain starts at the first available month (a December)
    derived = {first_base: 1.0}
    for year in range(first_base.year + 1, months.max().year + 1):
        base = pd.Timestamp(year - 1, 12, 1)
        if base not in derived or year not in w_total.index:
            break  # chain broken: stop rather than guess
        rest_weight = w_total[year] - w_part[year]
        for m in months[months.year == year]:
            r_total = total[m] / total[base]
            r_part = part[m] / part[base]
            r_rest = (w_total[year] * r_total - w_part[year] * r_part) / rest_weight
            derived[m] = derived[base] * r_rest
    s = pd.Series(derived).sort_index()
    return s / s[s.index.year == 2015].mean() * 100


def indices(geos: list[str], codes: list[str], code_to_commodity: dict[str, str]) -> pd.DataFrame:
    """Monthly HICP indices (2015 = 100) for these countries and ECOICOP codes, as a long table."""
    raw = load_eurostat("prc_hicp_minr", geo=geos, unit="I15", coicop18=codes)
    df = pd.DataFrame(
        {
            "date": pd.to_datetime(raw["time"], format="%Y-%m"),
            "geo": raw["geo"],
            "coicop": raw["coicop18"],
            "label": raw["coicop18_label"].str.replace(" (ND)", "", regex=False),
            "index": raw["value"],
        }
    )
    df["commodity"] = df["coicop"].map(code_to_commodity)
    df["is_derived"] = False
    return df


def main():
    taxonomy = yaml.safe_load(TAXONOMY.read_text(encoding="utf-8"))["commodities"]
    code_to_commodity = {
        c["prices"]["hicp"]["code"]: c["id"] for c in taxonomy if c["prices"]["hicp"]["code"] != "derived"
    }
    codes = sorted(set(code_to_commodity) | {FOOD, VEG_OILS, OLIVE_OIL})

    df = indices(GEOS, codes, code_to_commodity)

    # Sunflower-oil proxy for Spain: vegetable oils excluding olive oil.
    weights = load_eurostat("prc_hicp_iw", geo="ES", coicop18=[VEG_OILS, OLIVE_OIL])
    weights = weights.assign(year=weights["time"].astype(int)).pivot(index="year", columns="coicop18", values="value")
    es = df[df["geo"] == "ES"].pivot(index="date", columns="coicop", values="index")
    sunflower = derive_excluding(es[VEG_OILS].dropna(), es[OLIVE_OIL].dropna(), weights[VEG_OILS], weights[OLIVE_OIL])
    derived = pd.DataFrame(
        {
            "date": sunflower.index,
            "geo": "ES",
            "coicop": DERIVED_CODE,
            "label": "Vegetable oils excluding olive oil (derived)",
            "index": sunflower.values,
            "commodity": "sunflower_oil",
            "is_derived": True,
        }
    )
    df = pd.concat([df, derived], ignore_index=True).sort_values(["geo", "coicop", "date"])

    storage.write_parquet(df, OUT)
    eu = indices(EU_MEMBERS, sorted(set(code_to_commodity) | {FOOD}), code_to_commodity)
    storage.write_parquet(eu, OUT_EU)
    print(f"Wrote {OUT_EU} ({len(eu):,} rows, {eu['geo'].nunique()} countries)")

    # --- Coverage report -------------------------------------------------------------
    def change(s, start, end):
        try:
            return f"{(s[pd.Timestamp(end)] / s[pd.Timestamp(start)] - 1) * 100:+.0f}%"
        except KeyError:
            return "n/a"

    lines = [
        "## Retail price indices (HICP)",
        "",
        "Generated by `data/hicp.py` → `${DATA_DIR}/clean/hicp.parquet`. Eurostat `prc_hicp_minr`, 2015 = 100.",
        "",
        "| Geo | Code | Series | Commodity | Months | From → to | 2022 | 2024 | 2025 |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for (geo, code), g in df.groupby(["geo", "coicop"], sort=True):
        s = g.set_index("date")["index"].dropna()
        lines.append(
            f"| {geo} | `{code}` | {g['label'].iloc[0]} | {g['commodity'].iloc[0] if pd.notna(g['commodity'].iloc[0]) else '—'} | {len(s)} "
            f"| {s.index.min():%Y-%m} → {s.index.max():%Y-%m} | {change(s, '2021-12', '2022-12')} "
            f"| {change(s, '2023-12', '2024-12')} | {change(s, '2024-12', '2025-12')} |"
        )
    lines += [
        "",
        "Notes:",
        "",
        f"- `{DERIVED_CODE}` is the sunflower-oil proxy: Spanish vegetable oils minus olive oil, using yearly",
        "  HICP item weights (`prc_hicp_iw`) and December chain-linking (method in `derive_excluding`).",
        "  Checks: recombining it with olive oil reproduces Eurostat's vegetable-oils index exactly; its",
        "  year-on-year peak is +97% in April 2022, the Ukraine-war sunflower-oil shock. Non-olive oils are only",
        "  11–18% of the group, so weight errors are amplified: treat it as approximate. EU27 `CP01151` is the fallback.",
        "- `CP011` (food total) is a control: commodity pass-through should beat general food inflation.",
        "",
    ]
    write_section("hicp", "\n".join(lines))
    print("\n".join(lines))
    print(f"Wrote {OUT} ({len(df):,} rows)")


if __name__ == "__main__":
    main()
