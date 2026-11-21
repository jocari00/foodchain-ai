"""Optimizer on a tiny synthetic world: sugar can be swapped for erythritol, palm oil for sunflower oil."""

import numpy as np
import pytest

from models.optimizer import ga, nutriscore
from models.optimizer import recipe as R

TOKENS = ["en:sugar", "en:erythritol", "en:wheat-flour", "en:palm-oil", "en:sunflower-oil", "en:cocoa", "en:salt"]
#                      kcal  fat  sat  carb sugars fiber prot  salt
PROFILE = {
    "en:sugar":         (400, 0, 0, 100, 100, 0, 0, 0),
    "en:erythritol":    (20, 0, 0, 100, 0, 0, 0, 0),
    "en:wheat-flour":   (350, 1, 0.2, 72, 1, 3, 10, 0),
    "en:palm-oil":      (880, 100, 50, 0, 0, 0, 0, 0),
    "en:sunflower-oil": (880, 100, 10, 0, 0, 0, 0, 0),
    "en:cocoa":         (350, 20, 12, 30, 1, 25, 20, 0),
    "en:salt":          (0, 0, 0, 0, 0, 0, 0, 99),
}
NUTRIENTS = ["energy-kcal", "fat", "saturated-fat", "carbohydrates", "sugars", "fiber", "proteins", "salt"]


def make_ctx(pmi_default=0.5):
    profiles = {n: np.array([PROFILE[t][i] for t in TOKENS], dtype=float) for i, n in enumerate(NUTRIENTS)}
    functions = {"en:sugar": {"sweetener"}, "en:erythritol": {"sweetener"}, "en:wheat-flour": {"structure"},
                 "en:palm-oil": {"fat"}, "en:sunflower-oil": {"fat"}, "en:cocoa": {"flavour_ingredient"},
                 "en:salt": {"flavouring"}}
    commodity = {"en:sugar": "sugar", "en:palm-oil": None, "en:sunflower-oil": "sunflower_oil", "en:cocoa": "cocoa"}
    pmi = {tuple(sorted((a, b))): pmi_default for a in TOKENS for b in TOKENS if a < b}
    substitutes = {"en:sugar": ["en:erythritol"], "en:palm-oil": ["en:sunflower-oil"]}
    return R.Context(TOKENS, profiles, functions, commodity, pmi, substitutes)


BISCUIT = {"en:wheat-flour": 0.40, "en:sugar": 0.30, "en:palm-oil": 0.20, "en:cocoa": 0.08, "en:salt": 0.02}


def test_nutrition_of_a_recipe_is_the_weighted_sum_of_profiles():
    n = R.nutrients({"en:sugar": 0.5, "en:palm-oil": 0.5}, make_ctx())
    assert n["sugars"] == pytest.approx(50) and n["energy-kcal"] == pytest.approx(640)


def test_constraints_function_loss_and_big_shifts_are_caught():
    ctx = make_ctx()
    assert not R.check(R.normalize({t: s for t, s in BISCUIT.items() if t != "en:sugar"}), BISCUIT, ctx, 0.10)["functions_kept"]
    assert R.check(BISCUIT, BISCUIT, ctx, 0.10) == {"functions_kept": True, "plausible": True, "within_shift": True, "known_ingredients": True}
    assert not R.check({**BISCUIT, "en:sugar": 0.10, "en:wheat-flour": 0.6}, BISCUIT, ctx, 0.10)["within_shift"]


def test_implausible_swap_is_rejected():
    ctx = make_ctx()
    for pair in list(ctx.pmi):
        if "en:erythritol" in pair:
            ctx.pmi[pair] = -5.0
    swapped = R.normalize({**BISCUIT, "en:sugar": 0.20, "en:erythritol": 0.10})
    assert not R.check(swapped, BISCUIT, ctx, 0.10)["plausible"]


def test_optimizer_improves_nutriscore_by_swapping_and_keeps_every_constraint():
    ctx = make_ctx()
    p = ga.Problem(BISCUIT, ctx, goal="nutriscore", seed=1)
    best = ga.optimize(p, budget=1500)
    assert best, "no valid reformulation found"
    result = ga.evaluate(best[0], p)
    assert result["valid"] and result["points_gained"] >= 1
    assert "en:erythritol" in best[0] or best[0]["en:sugar"] < BISCUIT["en:sugar"]
    assert abs(sum(best[0].values()) - 1) < 1e-9


def test_exposure_goal_cuts_the_commodity_share():
    p = ga.Problem(BISCUIT, make_ctx(), goal="exposure", commodity="sugar", seed=2)
    best = ga.optimize(p, budget=1500)
    assert best and ga.evaluate(best[0], p)["exposure_cut"] >= 5  # at least 5 points of sugar gone


def test_ga_is_deterministic_and_at_least_as_good_as_random_search_on_the_same_budget():
    p = ga.Problem(BISCUIT, make_ctx(), goal="both", commodity="sugar", seed=3)
    first, again = ga.optimize(p, budget=1200), ga.optimize(p, budget=1200)
    assert first == again
    rs = ga.random_search(p, budget=1200)
    assert ga.evaluate(first[0], p)["fitness"] >= ga.evaluate(rs[0], p)["fitness"]


def test_unknown_goal_is_refused():
    with pytest.raises(ValueError):
        ga.Problem(BISCUIT, make_ctx(), goal="cheaper")


def test_nothing_valid_returns_an_empty_list_not_the_original():
    ctx = make_ctx()
    ctx.substitutes = {}
    p = ga.Problem({"en:salt": 1.0}, ctx, goal="nutriscore")
    assert ga.optimize(p, budget=100) == []

def test_share_is_never_shifted_between_two_forms_of_the_same_commodity():  # QA2-18
    import random
    ctx = make_ctx()
    ctx.commodity["en:palm-oil"] = "sunflower_oil"  # stands in for "high-oleic sunflower oil": same commodity as en:sunflower-oil
    recipe = {"en:sunflower-oil": 0.5, "en:palm-oil": 0.5}
    p = ga.Problem(recipe, ctx, goal="nutriscore")
    rng = random.Random(0)
    assert all(ga.shift_move(recipe, p, rng) == recipe for _ in range(50))


def test_crossover_gives_the_same_recipe_whatever_the_dict_order():  # QA4: results changed with PYTHONHASHSEED
    import random
    p = ga.Problem({"en:sugar": 0.5, "en:salt": 0.5}, make_ctx(), goal="nutriscore")
    a = {"en:sugar": 0.4, "en:salt": 0.3, "en:palm-oil": 0.3}
    b = {"en:salt": 0.6, "en:sugar": 0.4}
    one = ga.crossover(a, b, p, random.Random(3))
    two = ga.crossover(dict(reversed(list(a.items()))), dict(reversed(list(b.items()))), p, random.Random(3))
    assert list(one.items()) == list(two.items())


def test_additives_rise_by_at_most_one_point():  # QA4: Coca-Cola got 6.5% phosphoric acid in place of sugar
    p = ga.Problem({"en:sugar": 0.10, "en:e338": 0.02, "en:water": 0.88}, make_ctx(), goal="nutriscore")
    out = ga.repair({"en:sugar": 0.0, "en:e338": 0.10, "en:natural-flavouring": 0.05, "en:water": 0.85}, p)
    # capped at original + 1 point before the shares are rescaled to 100%, so allow the rescale's few tenths
    assert out["en:e338"] <= 0.035 and out.get("en:natural-flavouring", 0.0) <= 0.012
    assert ga.repair({"en:sugar": 0.2, "en:water": 0.8}, p)["en:sugar"] > 0.15   # ordinary ingredients keep the 10-point rule


def test_bulk_polyol_sweeteners_are_not_capped_like_additives():  # #146 review: maltitol is E965 but used by the tens of %
    assert ga.ADDITIVE.search("en:e338") and ga.ADDITIVE.search("en:e150d") and ga.ADDITIVE.search("en:natural-flavouring")
    assert not any(ga.ADDITIVE.search(t) for t in ["en:e420", "en:e965", "en:e968", "en:e953", "en:sugar", "en:maltitol"])
    assert ga.ADDITIVE.search("en:e951") and ga.ADDITIVE.search("en:e955") and ga.ADDITIVE.search("en:e4202")  # aspartame, sucralose: tiny amounts
