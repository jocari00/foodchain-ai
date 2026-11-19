"""End to end on a synthetic OFF: nutrient model, context, evaluation, and the files the batch steps write."""

import duckdb
import numpy as np
import pandas as pd
import pytest

from models.optimizer import context, evaluate, nutrients
from models.optimizer.tests.test_optimizer import NUTRIENTS, PROFILE, TOKENS


def build_world(tmp_path, n=900, seed=5):
    rng = np.random.default_rng(seed)
    (tmp_path / "clean").mkdir()
    ingredient_rows, product_rows = [], []
    for i in range(n):
        code = f"{200000 + i}"
        chosen = rng.choice(TOKENS, size=rng.integers(3, 6), replace=False)
        w = rng.dirichlet(np.ones(len(chosen)))
        for idx, (token, share) in enumerate(zip(chosen, w)):
            ingredient_rows.append({"code": code, "idx": idx, "depth": 0, "ingredient_id": token,
                                    "text_norm": token.split(":")[1].replace("-", " "), "percent_estimate": 100 * share})
        values = {k: sum(share * PROFILE[t][j] for t, share in zip(chosen, w)) for j, k in enumerate(NUTRIENTS)}
        product_rows.append({"code": code, "nutriments": [{"name": k, "100g": float(v)} for k, v in values.items()],
                             "nutriscore_grade": "c"})
    con = duckdb.connect()
    for name, rows in (("ingredients", ingredient_rows), ("off_spain", product_rows)):
        con.register("frame", pd.DataFrame(rows))
        con.sql(f"COPY frame TO '{(tmp_path / 'clean' / (name + '.parquet')).as_posix()}' (FORMAT parquet)")
    return tmp_path


@pytest.fixture()
def world(tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_DIR", str(build_world(tmp_path)))
    return tmp_path


def test_recipes_and_nutrients_load_with_shares_summing_to_one(world):
    recipes = nutrients.load_recipes(f"{world.as_posix()}/clean/ingredients.parquet")
    assert len(recipes) == 900 and all(abs(sum(r.values()) - 1) < 1e-9 for r in recipes.values())
    values = nutrients.load_nutrients(f"{world.as_posix()}/clean/off_spain.parquet", set(recipes))
    assert set(values["200000"]) >= {"energy-kcal", "sugars", "salt"}


def test_nutrient_model_beats_the_mean_baseline_on_held_out_products(world):
    recipes = nutrients.load_recipes(f"{world.as_posix()}/clean/ingredients.parquet")
    values = nutrients.load_nutrients(f"{world.as_posix()}/clean/off_spain.parquet", set(recipes))
    report = nutrients.evaluate(recipes, values)
    energy = report["nutrients"]["energy-kcal"]
    assert energy["mae"] < energy["baseline_mae"] / 5 and report["grade_agreement"] > 0.9


def test_pmi_is_positive_for_pairs_that_always_go_together():
    recipes = {f"p{i}": {"a": 0.5, "b": 0.5} for i in range(30)} | {f"q{i}": {"c": 1.0} for i in range(30)}
    pmi = context.compute_pmi(recipes, {"a", "b", "c"})
    assert pmi[("a", "b")] > 0.5 and ("a", "c") not in pmi


def test_substitution_table_keeps_only_tokens_that_have_a_profile():
    table = context.substitution_table({"en:sugar", "en:erythritol", "en:salt"})
    assert table["en:sugar"] == ["en:erythritol"] and "en:salt" not in table


def test_load_context_needs_the_nutrient_table(tmp_path):
    with pytest.raises(FileNotFoundError):
        context.load_context(str(tmp_path))


def test_evaluation_runs_end_to_end_and_writes_the_c9_row(world, monkeypatch):
    results = world / "RESULTS.md"
    results.write_text("| Model | Task |\n|---|---|\n| C1 linker v0 | x |\n", encoding="utf-8")
    monkeypatch.setattr(evaluate, "RESULTS", results)
    monkeypatch.setenv("MLFLOW_TRACKING_URI", f"file:{world / 'mlruns'}")
    evaluate.main(["--products", "15", "--budget", "300"])
    text = results.read_text(encoding="utf-8")
    assert "| C1 linker v0 | x |" in text and "| C9 reformulation optimizer v0 |" in text


def test_summary_counts_a_missing_result_as_not_improved():
    ok = {"improved": True, "points_gained": 2, "exposure_cut": 0.0}
    summary = evaluate.summarize({"nutriscore": {"ga": [ok, None], "random": [None, None]}})
    assert summary["nutriscore"]["ga"]["improved"] == 0.5 and summary["nutriscore"]["ga"]["found_valid"] == 0.5
    assert summary["nutriscore"]["random"]["improved"] == 0.0
