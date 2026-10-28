"""C4 supply-shock detector: one row per (country, harvest year) with features known before the harvest.

Target: bad harvest = production more than 10% below its trailing 5-year mean (data/climate.py).
FAOSTAT years are calendar years and cocoa seasons run Oct-Sep, so both the same-year and the previous-year
Apr-Sep weather are offered as features; the model weighs them.
"""

import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "data"))
from climate import season_rain_anomaly  # noqa: E402

COUNTRIES = ["CIV", "GHA"]
FEATURES = ["oni_late_prev", "oni_early", "rain_prev", "rain_same", "temp_prev", "temp_same", "prev_anomaly"]


def season_temp_anomaly(w: pd.DataFrame, months=(4, 9)) -> pd.Series:
    """Mean temperature anomaly (deg C) over the months, per (country, year)."""
    season = w[w["date"].dt.month.between(*months)]
    return season.groupby(["country", season["date"].dt.year.rename("year")])["t2m_anomaly_c"].mean()


def oni_window(e: pd.DataFrame, year: int, first_month: int, last_month: int) -> float | None:
    """Mean El Nino index over [first_month, last_month] of `year` (seasons dated at their middle month)."""
    sel = e[(e["date"].dt.year == year) & e["date"].dt.month.between(first_month, last_month)]
    return float(sel["oni"].mean()) if len(sel) else None


def build_rows(h: pd.DataFrame, e: pd.DataFrame, w: pd.DataFrame) -> pd.DataFrame:
    rain, temp = season_rain_anomaly(w), season_temp_anomaly(w)
    h = h[h["country"].isin(COUNTRIES)].sort_values(["country", "year"])
    prev = h.set_index(["country", "year"])["production_anomaly"]
    # One extra year per country after the last harvest FAOSTAT reports: its features may already be known,
    # which makes it a genuine forecast (target unknown).
    future = pd.DataFrame([{"country": c, "year": int(h.loc[h["country"] == c, "year"].max()) + 1,
                            "bad_harvest": None, "production_anomaly": None} for c in COUNTRIES])
    rows = []
    for r in pd.concat([h, future], ignore_index=True).itertuples():
        y, c = r.year, r.country
        rows.append({
            "country": c, "year": y, "bad_harvest": r.bad_harvest, "production_anomaly": r.production_anomaly,
            "oni_late_prev": oni_window(e, y - 1, 7, 12),   # El Nino building up before the main crop
            "oni_early": oni_window(e, y, 1, 3),
            "rain_prev": rain.get((c, y - 1)), "rain_same": rain.get((c, y)),
            "temp_prev": temp.get((c, y - 1)), "temp_same": temp.get((c, y)),
            "prev_anomaly": prev.get((c, y - 1)),           # last year's harvest, known before this one
        })
    df = pd.DataFrame(rows).dropna(subset=FEATURES)  # every feature known (weather data starts in 1981)
    return df.reset_index(drop=True)


def split_labelled(df: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """(rows with a known outcome, future rows to forecast)."""
    known = df["production_anomaly"].notna()
    labelled = df[known].astype({"bad_harvest": bool}).reset_index(drop=True)
    return labelled, df[~known].reset_index(drop=True)


def rolling_origin(rows: pd.DataFrame, first_test_year: int):
    """Yield (train, test) with train = all years strictly before the test year: never looks ahead."""
    for year in sorted(rows.loc[rows["year"] >= first_test_year, "year"].unique()):
        yield rows[rows["year"] < year], rows[rows["year"] == year]
