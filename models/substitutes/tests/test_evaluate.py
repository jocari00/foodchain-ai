"""precision@5 from a tiny labelled sheet."""

import pandas as pd

from models.substitutes.evaluate import score


def test_precision_exposure_drop_and_coverage():
    sheet = pd.DataFrame({
        "product_code": ["p1"] * 3 + ["p2"] * 2, "commodity": ["cocoa"] * 5,
        "candidate_code": ["a", "b", "c", "d", "e"], "sensible": [1, 0, 1, 1, 0],
    })
    key = pd.DataFrame([
        ("p1", "cocoa", "a", "ours", 1, 20.0), ("p1", "cocoa", "c", "ours", 2, 10.0),
        ("p2", "cocoa", "d", "ours", 1, 30.0),
        ("p1", "cocoa", "a", "closest_nutrition", 1, 20.0), ("p1", "cocoa", "b", "closest_nutrition", 2, -5.0),
        ("p2", "cocoa", "e", "random", 1, 0.0),
    ], columns=["product_code", "commodity", "candidate_code", "method", "rank", "exposure_drop_pp"])
    t = score(sheet, key)
    assert t.loc["ours", "precision_at_5"] == 1.0          # p1: a, c sensible; p2: d sensible
    assert t.loc["ours", "exposure_drop_pp"] == 22.5       # mean of p1 (15) and p2 (30)
    assert t.loc["closest_nutrition", "precision_at_5"] == 0.5
    assert t.loc["random", "coverage"] == 0.5              # only p2 got a random candidate
