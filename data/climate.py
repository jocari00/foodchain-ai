"""Climate and harvest data for the supply-shock detector (C4), cocoa in Côte d'Ivoire and Ghana first.

Sources (free, no API key):
- FAOSTAT production bulk file (crops): yearly cocoa production, area, yield → the **target** (bad harvest?)
- NOAA CPC Oceanic Niño Index (ONI): El Niño / La Niña, 3-month seasons since 1950
- NASA POWER monthly point data (MERRA-2 based): rainfall and temperature at cocoa-belt locations since 1981.
  Used instead of CHIRPS/ERA5 for v0: same signal (anomalies over cocoa regions) through a small API,
  no multi-GB grids. EM-DAT (disasters) needs a human registration: see issue #26.

Outputs (${DATA_DIR}/clean/):
    harvests.parquet  country, year, production_t, area_ha, yield_t_ha, production anomaly vs trailing 5y, bad_harvest
    enso.parquet      date (middle month of the season), season, oni
    climate.parquet   country, date, precip_mm_day, t2m_c, and anomalies vs the 1991–2020 monthly normal
    "Climate and harvests" section of docs/DATA_REPORT.md

Run from the repo root: python data/climate.py
"""

import json
import urllib.request
import zipfile
from pathlib import Path

import pandas as pd

import storage
from report_utils import write_section

FAOSTAT_URL = "https://bulks-faostat.fao.org/production/Production_Crops_Livestock_E_All_Data_(Normalized).zip"
ONI_URL = "https://www.cpc.ncep.noaa.gov/data/indices/oni.ascii.txt"
POWER_URL = (
    "https://power.larc.nasa.gov/api/temporal/monthly/point?parameters=PRECTOTCORR,T2M&community=AG"
    "&longitude={lon}&latitude={lat}&start={start}&end={end}&format=JSON"
)

COCOA_ITEM = 661                                # FAOSTAT "Cocoa beans"
COUNTRIES = {107: "CIV", 81: "GHA", 5000: "WLD"}  # FAOSTAT area codes → ISO3 (WLD = world total)
# Cocoa-belt locations (lat, lon): the main producing regions of each country.
LOCATIONS = {
    "CIV": [(5.78, -6.60), (6.88, -6.45), (4.75, -6.64), (6.73, -3.49)],  # Soubré, Daloa, San-Pédro, Abengourou
    "GHA": [(6.69, -1.62), (7.34, -2.33), (6.21, -2.49), (6.10, -0.25)],  # Kumasi, Sunyani, Sefwi Wiawso, Eastern
}
POWER_START = 1981
BAD_HARVEST = -0.10   # production more than 10% below the trailing 5-year mean
NORMAL = (1991, 2020)  # climate normal for anomalies (WMO standard period)
SEASONS = {"DJF": 1, "JFM": 2, "FMA": 3, "MAM": 4, "AMJ": 5, "MJJ": 6, "JJA": 7, "JAS": 8, "ASO": 9,
           "SON": 10, "OND": 11, "NDJ": 12}  # season → its middle month


def fetch(url: str, timeout: int = 300) -> bytes:
    with urllib.request.urlopen(url, timeout=timeout) as response:
        return response.read()


def raw_faostat_zip() -> Path:
    """Local copy of the FAOSTAT bulk file (34 MB zip, 545 MB CSV inside), downloaded once."""
    local = Path("data/raw/faostat/production.zip")
    if not local.exists():
        local.parent.mkdir(parents=True, exist_ok=True)
        local.write_bytes(fetch(FAOSTAT_URL, timeout=600))
    return local


def harvests() -> pd.DataFrame:
    z = zipfile.ZipFile(raw_faostat_zip())
    name = next(n for n in z.namelist() if n.endswith(".csv") and "All_Data" in n)
    parts = []
    with z.open(name) as f:
        for chunk in pd.read_csv(f, encoding="latin-1", chunksize=500_000,
                                 usecols=["Area Code", "Item Code", "Element", "Year", "Unit", "Value"]):
            parts.append(chunk[(chunk["Item Code"] == COCOA_ITEM) & chunk["Area Code"].isin(COUNTRIES)])
    df = pd.concat(parts)
    df["country"] = df["Area Code"].map(COUNTRIES)
    wide = df.pivot_table(index=["country", "Year"], columns="Element", values="Value").reset_index()

    out = pd.DataFrame({
        "country": wide["country"],
        "year": wide["Year"].astype(int),
        "production_t": wide["Production"],
        "area_ha": wide["Area harvested"],
    })
    # Kept for reference only: FAOSTAT back-computes area from an assumed yield for these countries (Ghana's
    # yield rises ~0.01 t/ha every year while production halves), so yield does not show harvest shocks.
    out["yield_t_ha"] = out["production_t"] / out["area_ha"]
    return label_bad_harvests(out)


def label_bad_harvests(out: pd.DataFrame) -> pd.DataFrame:
    """Production anomaly vs the trailing 5-year mean (past years only: the label never uses the future)."""
    out = out.sort_values(["country", "year"]).reset_index(drop=True)
    out["production_trailing5"] = out.groupby("country")["production_t"].transform(
        lambda s: s.shift(1).rolling(5).mean())
    out["production_anomaly"] = out["production_t"] / out["production_trailing5"] - 1
    out["bad_harvest"] = out["production_anomaly"] < BAD_HARVEST
    return out


def enso() -> pd.DataFrame:
    return parse_oni(fetch(ONI_URL).decode())


def parse_oni(text: str) -> pd.DataFrame:
    """NOAA's ONI text table → one row per 3-month season, dated at its middle month."""
    rows = []
    for line in text.splitlines()[1:]:
        if not line.strip():
            continue
        season, year, _total, anomaly = line.split()
        month = SEASONS[season]
        # NDJ's middle month (Dec) belongs to the year printed; DJF's (Jan) too.
        rows.append({"date": pd.Timestamp(int(year), month, 1), "season": season, "oni": float(anomaly)})
    return pd.DataFrame(rows).sort_values("date", ignore_index=True)


def weather(end_year: int) -> pd.DataFrame:
    frames = []
    for country, points in LOCATIONS.items():
        for lat, lon in points:
            data = json.loads(fetch(POWER_URL.format(lat=lat, lon=lon, start=POWER_START, end=end_year)))
            p = data["properties"]["parameter"]
            df = pd.DataFrame({"precip_mm_day": p["PRECTOTCORR"], "t2m_c": p["T2M"]})
            df = df[~df.index.str.endswith("13")]          # "YYYY13" = annual mean, not a month
            df.index = pd.to_datetime(df.index, format="%Y%m")
            frames.append(df.replace(-999.0, pd.NA).astype(float).assign(country=country))
    # Average the locations of each country (regional cocoa-belt signal).
    df = pd.concat(frames).reset_index(names="date").groupby(["country", "date"], as_index=False).mean()
    normal = df[df["date"].dt.year.between(*NORMAL)].assign(month=lambda d: d["date"].dt.month)
    clim = normal.groupby(["country", "month"])[["precip_mm_day", "t2m_c"]].mean()
    df = df.assign(month=df["date"].dt.month).join(clim, on=["country", "month"], rsuffix="_normal")
    df["precip_anomaly_mm_day"] = df["precip_mm_day"] - df["precip_mm_day_normal"]
    df["t2m_anomaly_c"] = df["t2m_c"] - df["t2m_c_normal"]
    return df.drop(columns=["month", "t2m_c_normal"])


def season_rain_anomaly(w: pd.DataFrame, months=(4, 9)) -> pd.Series:
    """Rain total over the months vs the normal total for the same months, in %, per (country, year).
    (Totals, not the mean of monthly %: dry months with tiny normals would dominate a mean of %.)"""
    season = w[w["date"].dt.month.between(*months)]
    totals = season.groupby(["country", season["date"].dt.year.rename("year")])[
        ["precip_mm_day", "precip_mm_day_normal"]].sum()
    return (totals["precip_mm_day"] / totals["precip_mm_day_normal"] - 1) * 100


def main():
    h = harvests()
    e = enso()
    last_full_year = pd.Timestamp.today().year - 1
    w = weather(last_full_year)

    con = storage.connect()
    for df, name in [(h, "harvests"), (e, "enso"), (w, "climate")]:
        storage.write_parquet(df, storage.path("clean", f"{name}.parquet"), con)

    # --- Report: coverage + the 2023/24 cocoa crisis as a check ---------------------------------
    cocoa = h[h["country"].isin(["CIV", "GHA"])]
    rain = season_rain_anomaly(w)  # Apr–Sep rain feeds the main crop harvested from October
    oni_year = e.groupby(e["date"].dt.year)["oni"].mean()
    recent = cocoa[cocoa["year"] >= 2015].copy()
    recent["rain_same"] = [rain.get((c, y)) for c, y in zip(recent["country"], recent["year"])]
    recent["rain_prev"] = [rain.get((c, y - 1)) for c, y in zip(recent["country"], recent["year"])]
    recent["oni_prev_year"] = [oni_year.get(y - 1) for y in recent["year"]]
    decade = w.groupby(["country", (w["date"].dt.year // 10 * 10).rename("decade")])["precip_mm_day"].mean() * 365

    lines = [
        "## Climate and harvests (C4 inputs)",
        "",
        "Generated by `data/climate.py` → `harvests.parquet`, `enso.parquet`, `climate.parquet` in `${DATA_DIR}/clean/`.",
        "Sources: FAOSTAT (cocoa beans), NOAA ONI, NASA POWER (4 cocoa-belt locations per country, averaged).",
        "",
        "| Table | Coverage |",
        "|---|---|",
        f"| Harvests (CIV, GHA, world) | {h['year'].min()}–{h['year'].max()}, {len(cocoa):,} country-years; "
        f"**{int(cocoa['bad_harvest'].sum())} bad harvests** (production < trailing 5-year mean − 10%) |",
        f"| ENSO (ONI) | {e['date'].min():%Y-%m} → {e['date'].max():%Y-%m} ({len(e):,} seasons) |",
        f"| Weather (rain, temperature) | {w['date'].min():%Y-%m} → {w['date'].max():%Y-%m}, anomalies vs {NORMAL[0]}–{NORMAL[1]} |",
        "",
        "Recent cocoa harvests vs the previous year's conditions (the 2023/24 crisis should stand out):",
        "",
        "| Country | Year | Production (kt) | vs trailing 5y | Bad harvest | Rain Apr–Sep same year | Rain Apr–Sep prev. year | ONI prev. year |",
        "|---|---|---|---|---|---|---|---|",
    ]
    fmt = lambda v, f: f.format(v) if pd.notna(v) else "n/a"  # noqa: E731
    for r in recent.itertuples():
        lines.append(f"| {r.country} | {r.year} | {r.production_t / 1000:,.0f} | {fmt(r.production_anomaly, '{:+.0%}')} | "
                     f"{'**yes**' if r.bad_harvest else ''} | {fmt(r.rain_same, '{:+.0f}%')} | "
                     f"{fmt(r.rain_prev, '{:+.0f}%')} | {fmt(r.oni_prev_year, '{:+.2f}')} |")
    lines += [
        "",
        "Notes:",
        "",
        "- Harvests are yearly: ~60 points per country and few bad years. C4's baseline is climatology",
        "  (the base rate of bad years); report AUC honestly.",
        "- FAOSTAT years are calendar years; cocoa seasons run Oct–Sep, so it's unclear whether a year's harvest",
        "  depends on that year's or the previous year's rains: both are shown; C4 should test both.",
        "- **Yield is not usable as a target:** FAOSTAT back-computes the harvested area from an assumed yield for",
        "  these countries (Ghana's yield rises ~0.01 t/ha every year while production halves). Production is used.",
        "- **Possible rainfall drift in NASA POWER:** average rain per decade jumps around 2010 ("
        + ", ".join(f"{c} {int(d)}s {v:,.0f} mm" for (c, d), v in decade.items() if d >= 2000 and d <= 2010)
        + " per year). It may be real or a data artifact: cross-check against CHIRPS before relying on rain levels.",
        "- EM-DAT disasters are not included yet (needs a free registration; issue #26).",
        "",
    ]
    write_section("climate", "\n".join(lines))
    print("\n".join(lines))


if __name__ == "__main__":
    main()
