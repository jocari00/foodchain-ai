"""Download helpers for external price data (World Bank Pink Sheet, Eurostat API)."""

import io
import json
import urllib.parse
import urllib.request

import pandas as pd

# The World Bank changes this URL with each release. If it 404s, copy the new
# "Monthly prices" link from https://www.worldbank.org/en/research/commodity-markets
PINK_SHEET_URL = (
    "https://thedocs.worldbank.org/en/doc/74e8be41ceb20fa0da750cda2f6b9e4e-0050012026"
    "/related/CMO-Historical-Data-Monthly.xlsx"
)
EUROSTAT_API = "https://ec.europa.eu/eurostat/api/dissemination/statistics/1.0/data/"


# The World Bank answers 403 Forbidden to Python's default User-Agent ("Python-urllib/3.x").
USER_AGENT = "Mozilla/5.0 (compatible; FoodChain-AI data scripts; +https://github.com/jocari00/foodchain-ai)"


def fetch(url: str) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=180) as response:
        return response.read()


def load_world_bank() -> pd.DataFrame:
    """Monthly prices in nominal USD: one column per series (e.g. "Cocoa"), index = month (Timestamp)."""
    raw = pd.read_excel(io.BytesIO(fetch(PINK_SHEET_URL)), sheet_name="Monthly Prices", header=None)
    # Header row is the one with the commodity names; units are on the next row.
    header = raw.index[raw.apply(lambda r: r.astype(str).str.contains("Cocoa").any(), axis=1)][0]
    df = raw.iloc[header + 2 :].copy()
    df.columns = raw.iloc[header]
    df.index = pd.to_datetime(df.iloc[:, 0].str.replace("M", "-"), format="%Y-%m")
    return df.drop(columns=df.columns[0]).apply(pd.to_numeric, errors="coerce")


def load_world_bank_units() -> dict[str, str]:
    """Unit per World Bank series, e.g. {"Cocoa": "($/kg)"}."""
    raw = pd.read_excel(io.BytesIO(fetch(PINK_SHEET_URL)), sheet_name="Monthly Prices", header=None)
    header = raw.index[raw.apply(lambda r: r.astype(str).str.contains("Cocoa").any(), axis=1)][0]
    return dict(zip(raw.iloc[header], raw.iloc[header + 1]))


def load_eurostat(dataset: str, **filters) -> pd.DataFrame:
    """Any Eurostat dataset as a long table: one column per dimension (codes), plus `<dim>_label` and `value`.

    Filters are dimension=value or dimension=[values], e.g. load_eurostat("prc_hicp_minr", geo="ES", unit="I15").
    """
    params = [("format", "JSON"), ("lang", "en")]
    for dim, values in filters.items():
        for v in values if isinstance(values, (list, tuple)) else [values]:
            params.append((dim, v))
    data = json.loads(fetch(EUROSTAT_API + dataset + "?" + urllib.parse.urlencode(params)))
    if "error" in data:
        raise RuntimeError(f"Eurostat {dataset}: {data['error']}")

    # JSON-stat: values are keyed by a flat position over all dimensions (row-major).
    dims, sizes = data["id"], data["size"]
    codes = {d: {i: c for c, i in data["dimension"][d]["category"]["index"].items()} for d in dims}
    names = {d: data["dimension"][d]["category"].get("label", {}) for d in dims}
    rows = []
    for flat, value in data["value"].items():
        position, row = int(flat), {}
        for dim, size in reversed(list(zip(dims, sizes))):
            row[dim] = codes[dim][position % size]
            position //= size
        row["value"] = value
        rows.append(row)
    df = pd.DataFrame(rows)
    for dim in dims:
        if dim not in ("time", "freq") and len(names[dim]) > 0:
            df[f"{dim}_label"] = df[dim].map(names[dim])
    return df
