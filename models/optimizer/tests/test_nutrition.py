"""Nutri-Score 2023 (general foods) and the nutrient profiles learned from recipes (no real data)."""

import numpy as np
import pytest

from models.optimizer import nutrients, nutriscore


def test_thresholds_are_strict():
    assert nutriscore.points(335, nutriscore.ENERGY_KJ) == 0
    assert nutriscore.points(335.1, nutriscore.ENERGY_KJ) == 1
    assert nutriscore.points(5000, nutriscore.ENERGY_KJ) == 10
    assert nutriscore.points(51.1, nutriscore.SUGARS_G) == 15
    assert nutriscore.points(4.1, nutriscore.SALT_G) == 20


def test_fruit_veg_points():
    assert [nutriscore.fruit_veg_points(x) for x in (0, 40, 41, 61, 81)] == [0, 0, 1, 2, 5]


def test_score_hand_computed():
    # energy 2000 kJ -> 5 ; sugars 30 -> 8 ; sat fat 5 -> 4 ; salt 0.5 -> 2 : N = 19 (>= 11, so no protein points)
    # fibre 5 -> 2 ; fruit/veg 0 : P = 2  ->  17
    assert nutriscore.score(2000, 30, 5, 0.5, protein=10, fibre=5) == 17
    # same food with 85% fruit/veg: the protein is counted again (10 g -> 4) and fruit/veg earns 5: 19 - (4 + 2 + 5) = 8
    assert nutriscore.score(2000, 30, 5, 0.5, protein=10, fibre=5, fruit_veg_pct=85) == 8


def test_grades():
    assert [nutriscore.grade(s) for s in (-5, 0, 1, 2, 3, 10, 11, 18, 19, 30)] == list("AABBCCDDEE")


def test_from_nutrients_converts_kcal_and_needs_every_nutrient():
    full = {"energy-kcal": 478, "sugars": 30, "saturated-fat": 5, "salt": 0.5, "proteins": 10, "fiber": 5}
    assert nutriscore.from_nutrients(full) == nutriscore.score(478 * 4.184, 30, 5, 0.5, 10, 5)
    assert nutriscore.from_nutrients({**full, "fiber": None}) is None
    assert nutriscore.from_nutrients({k: v for k, v in full.items() if k != "salt"}) is None


def synthetic_products(n=400, seed=3):
    rng = np.random.default_rng(seed)
    truth = {"sugar": {"energy-kcal": 400, "sugars": 100, "fiber": 0},
             "oil": {"energy-kcal": 880, "sugars": 0, "fiber": 0},
             "oats": {"energy-kcal": 370, "sugars": 1, "fiber": 10}}
    recipes, targets = {}, {}
    for i in range(n):
        w = rng.dirichlet([1, 1, 1])
        recipes[f"{100000 + i}"] = dict(zip(truth, w))
        targets[f"{100000 + i}"] = {k: float(sum(w[j] * truth[t][k] for j, t in enumerate(truth))) for k in ("energy-kcal", "sugars", "fiber")}
    return recipes, targets, truth


def test_profiles_are_recovered_and_never_negative():
    recipes, targets, truth = synthetic_products()
    tokens = nutrients.vocabulary(recipes, min_products=5)
    profiles = nutrients.fit_profiles(list(recipes.values()), list(targets.values()), tokens)
    for nutrient in ("energy-kcal", "sugars", "fiber"):
        assert (profiles[nutrient] >= 0).all()
        for token, values in truth.items():
            assert profiles[nutrient][tokens.index(token)] == pytest.approx(values[nutrient], abs=1.0)


def test_rare_tokens_are_pooled_into_rest_and_prediction_uses_it():
    recipes = {f"{i}": {"a": 1.0} for i in range(30)} | {"x1": {"rare1": 0.5, "a": 0.5}}
    tokens = nutrients.vocabulary(recipes, min_products=20)
    assert tokens == ["a", nutrients.REST]
    profiles = {"fat": np.array([10.0, 50.0])}
    assert nutrients.predict(profiles, tokens, {"rare1": 0.5, "a": 0.5})["fat"] == pytest.approx(30.0)


def test_evaluation_beats_the_mean_baseline_on_held_out_products():
    recipes, targets, _ = synthetic_products(600)
    report = nutrients.evaluate(recipes, targets)
    assert report["n_test"] > 20
    s = report["nutrients"]["energy-kcal"]
    assert s["mae"] < s["baseline_mae"] / 5
