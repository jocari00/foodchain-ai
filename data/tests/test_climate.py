"""Climate/harvest helpers: no network, hand-made inputs."""

import pandas as pd
import pytest

from climate import BAD_HARVEST, label_bad_harvests, parse_oni, season_rain_anomaly


def test_bad_harvest_uses_only_past_years():
    years = list(range(2000, 2008))
    prod = [100, 100, 100, 100, 100, 80, 100, 300]  # 2005 drops 20%; 2007 spikes
    df = label_bad_harvests(pd.DataFrame({"country": "CIV", "year": years, "production_t": prod}))
    row = df.set_index("year")
    assert pd.isna(row.loc[2004, "production_anomaly"])          # needs 5 previous years
    assert row.loc[2005, "production_anomaly"] == pytest.approx(-0.20)
    assert bool(row.loc[2005, "bad_harvest"]) is True
    # 2006's label must not change when a *future* year (2007) changes: no look-ahead
    df2 = label_bad_harvests(pd.DataFrame({"country": "CIV", "year": years, "production_t": prod[:-1] + [1]}))
    assert df2.set_index("year").loc[2006, "production_anomaly"] == row.loc[2006, "production_anomaly"]
    assert BAD_HARVEST == -0.10


def test_countries_are_labelled_separately():
    df = pd.DataFrame({"country": ["A"] * 6 + ["B"] * 6, "year": list(range(6)) * 2,
                       "production_t": [10] * 5 + [5] + [1000] * 6})
    out = label_bad_harvests(df).set_index(["country", "year"])
    assert out.loc[("A", 5), "production_anomaly"] == pytest.approx(-0.5)
    assert out.loc[("B", 5), "production_anomaly"] == pytest.approx(0)


def test_season_rain_uses_totals_not_mean_of_monthly_percentages():
    # Apr: normal 1 mm/day, actual 3 (+200%); May: normal 9, actual 9 (0%). Mean of % = +100%; totals = +20%.
    w = pd.DataFrame({
        "country": "CIV", "date": pd.to_datetime(["2023-04-01", "2023-05-01"]),
        "precip_mm_day": [3.0, 9.0], "precip_mm_day_normal": [1.0, 9.0],
    })
    assert season_rain_anomaly(w, months=(4, 5)).loc[("CIV", 2023)] == pytest.approx(20.0)


def test_parse_oni():
    text = " SEAS  YR   TOTAL   ANOM\n  DJF 2023  26.75  -0.68\n  NDJ 2023  28.72   1.95\n\n"
    df = parse_oni(text)
    assert df["season"].tolist() == ["DJF", "NDJ"]
    assert df["date"].tolist() == [pd.Timestamp("2023-01-01"), pd.Timestamp("2023-12-01")]
    assert df["oni"].tolist() == [-0.68, 1.95]
