"""C2 features, split and baselines on hand-made rows (no real data)."""

import numpy as np
import pandas as pd
import pytest

from features import NUTRIENTS, Encoder, is_test, labelled, lookup_baseline, position_baseline


def rows(**cols):
    n = len(next(iter(cols.values())))
    base = {"code": [f"c{i}" for i in range(n)], "position": [0] * n, "n_top": [3] * n,
            "ingredient_id": ["en:sugar"] * n, "category": ["en:biscuits"] * n, "category_broad": ["en:snacks"] * n,
            "commodity": ["sugar"] * n, "is_in_taxonomy": [True] * n, "has_children": [False] * n,
            "nova_group": [4.0] * n, "percent": [50.0] * n, **{k: [1.0] * n for k in NUTRIENTS}}
    base.update(cols)
    return pd.DataFrame(base)


def test_split_is_fixed_and_about_one_in_five():
    codes = [f"84{i:011d}" for i in range(5000)]
    first = [is_test(c) for c in codes]
    assert first == [is_test(c) for c in codes]  # deterministic
    assert 0.17 < np.mean(first) < 0.23


def test_labelled_keeps_only_valid_declared_percentages():
    r = rows(percent=[50.0, 0.0, 120.0, np.nan, 100.0])
    assert labelled(r)["percent"].tolist() == [50.0, 100.0]


def test_features_never_include_the_answer_or_offs_estimate():
    features = Encoder.CATEGORICAL + Encoder.NUMERIC
    for leaky in ["percent", "percent_estimate", "percent_min", "percent_max", "is_declared"]:
        assert leaky not in features


def test_encoder_maps_unseen_values_to_other():
    train = rows(ingredient_id=["en:sugar", "en:sugar", "en:salt"])
    enc = Encoder().fit(train)
    X = enc.transform(rows(ingredient_id=["en:sugar", "en:never-seen"]))
    assert X["ingredient_id"].tolist() == [enc.vocab["ingredient_id"]["en:sugar"], len(enc.vocab["ingredient_id"])]
    assert X["pos_rel"].tolist() == [0.0, 0.0]
    assert sum(enc.categorical_mask()) == len(Encoder.CATEGORICAL)


def test_position_baseline_uses_typical_share_of_kth_ingredient():
    train = rows(position=[0, 0, 1, 1], n_top=[2, 2, 2, 2], percent=[60.0, 80.0, 20.0, 40.0])
    pred = position_baseline(train)(rows(position=[0, 1], n_top=[2, 2]))
    assert pred.tolist() == [70.0, 30.0]


def test_lookup_baseline_falls_back_from_pair_to_ingredient_to_position():
    train = rows(ingredient_id=["en:cocoa"] * 5 + ["en:sugar"] * 5, category=["en:bars"] * 5 + ["en:x"] * 5,
                 percent=[70.0] * 5 + [30.0] * 5)
    predict = lookup_baseline(train, min_count=5)
    test = rows(ingredient_id=["en:cocoa", "en:sugar", "en:unknown"], category=["en:bars", "en:other", "en:bars"])
    assert predict(test).tolist() == pytest.approx([70.0, 30.0, 50.0])  # pair, ingredient only, position fallback
