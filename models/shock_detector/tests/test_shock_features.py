"""C4 features and evaluation split on hand-made data (no network, no real files)."""

import pandas as pd
import pytest

from shock_features import FEATURES, build_rows, rolling_origin, split_labelled


def toy():
    years = range(2000, 2004)
    h = pd.DataFrame([{"country": c, "year": y, "production_anomaly": -0.2 if y == 2002 else 0.0,
                       "bad_harvest": y == 2002} for c in ["CIV", "GHA"] for y in years])
    e = pd.DataFrame([{"date": pd.Timestamp(y, m, 1), "oni": float(y - 2000) + m / 100}
                      for y in range(1999, 2005) for m in range(1, 13)])
    w = pd.DataFrame([{"country": c, "date": pd.Timestamp(y, m, 1), "precip_mm_day": 2.0 if y == 2001 else 1.0,
                       "precip_mm_day_normal": 1.0, "t2m_anomaly_c": 0.5}
                      for c in ["CIV", "GHA"] for y in range(1999, 2005) for m in range(1, 13)])
    return h, e, w


def test_features_are_aligned_to_the_right_years():
    rows, _ = split_labelled(build_rows(*toy()))
    r = rows[(rows["country"] == "CIV") & (rows["year"] == 2002)].iloc[0]
    assert r["rain_prev"] == pytest.approx(100.0)     # 2001 was twice the normal: +100%
    assert r["rain_same"] == pytest.approx(0.0)       # 2002 normal
    assert r["oni_late_prev"] == pytest.approx(1 + (7 + 8 + 9 + 10 + 11 + 12) / 6 / 100)  # Jul-Dec 2001
    assert r["oni_early"] == pytest.approx(2 + 0.02)  # Jan-Mar 2002
    assert r["prev_anomaly"] == 0.0                   # the 2001 harvest
    assert bool(r["bad_harvest"]) is True


def test_first_year_without_previous_harvest_is_dropped_and_next_year_is_a_forecast():
    labelled, future = split_labelled(build_rows(*toy()))
    assert labelled["year"].min() == 2001             # 2000 has no previous harvest
    assert future[["country", "year"]].values.tolist() == [["CIV", 2004], ["GHA", 2004]]
    assert future["production_anomaly"].isna().all()
    assert set(FEATURES) <= set(future.columns) and future[FEATURES].notna().all().all()


def test_rolling_origin_never_looks_ahead():
    labelled, _ = split_labelled(build_rows(*toy()))
    splits = list(rolling_origin(labelled, 2002))
    assert [int(test["year"].iloc[0]) for _, test in splits] == [2002, 2003]
    for train, test in splits:
        assert train["year"].max() < test["year"].min()
        assert test["year"].nunique() == 1
