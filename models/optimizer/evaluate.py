"""Reformulation optimizer (C9) v0: the genetic algorithm vs random search on real products (model-eval skill).

Question: given a product and a goal, how often does the optimizer return a reformulation that (a) passes every
constraint and (b) really improves the goal (>= 1 Nutri-Score point, or >= 1 percentage point less exposure to a
commodity), compared with random search given the SAME number of evaluations?

Honest setup:
- the nutrient profiles are fitted on the TRAIN products only; the problems are drawn from the held-out TEST products
  (the same hash split as C7 and the nutrient model), so no profile has seen the product it is asked to reformulate;
- the plausibility table (ingredient-pair PMI) is also computed from the train products only;
- both methods use the same moves, the same constraints, the same budget and the same fixed seed;
- "points gained" is a difference inside the estimated-nutrition model (original vs candidate, both estimated), not
  a comparison with the product's printed label.
Also reported: how well the Nutri-Score implementation agrees with OFF's own grade (a check of nutriscore.py).

Run from the repo root: python models/optimizer/evaluate.py [--products 200 --budget 2000]
Outputs: console, MLflow run (experiment "optimizer"), the C9 row of docs/RESULTS.md.
"""

import argparse
import os
import random
import subprocess
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "data"))

from models.ingredient_bert import prepare  # noqa: E402
from models.optimizer import context as C  # noqa: E402
from models.optimizer import ga, nutrients as N, nutriscore  # noqa: E402
from models.optimizer import recipe as R  # noqa: E402

RESULTS = ROOT / "docs" / "RESULTS.md"
MIN_EXPOSURE_PCT = 5.0  # only ask to cut a commodity that is at least 5% of the recipe


def pick_problems(test_codes, recipes, ctx, n, seed):
    """Test products with >= 3 ingredients, a computable Nutri-Score and mostly known ingredients."""
    rng = random.Random(seed)
    codes = sorted(test_codes)
    rng.shuffle(codes)
    out = []
    for code in codes:
        r = recipes[code]
        if len(r) < 3 or R.unknown_share(r, ctx) > 0.2 or R.nutri_points(r, ctx) is None:
            continue
        out.append(code)
        if len(out) == n:
            break
    return out


def top_commodity(recipe, ctx):
    shares = {c: R.exposure(recipe, ctx, c) for c in {c for c in ctx.commodity.values() if c}}
    best = max(shares, key=shares.get, default=None)
    return best if best and shares[best] >= MIN_EXPOSURE_PCT else None


def run(recipes, ctx, codes, budget, seed):
    """{goal: {method: [per-problem results]}} for the three goals."""
    results = {g: {"ga": [], "random": []} for g in ga.GOALS}
    for code in codes:
        commodity = top_commodity(recipes[code], ctx)
        for goal in ga.GOALS:
            if goal != "nutriscore" and commodity is None:
                continue
            p = ga.Problem(recipes[code], ctx, goal=goal, commodity=commodity, seed=seed)
            for method, search in (("ga", ga.optimize), ("random", ga.random_search)):
                found = search(p, budget=budget)
                best = ga.evaluate(found[0], p) if found else None
                results[goal][method].append(best)
    return results


def summarize(results: dict) -> dict:
    summary = {}
    for goal, methods in results.items():
        summary[goal] = {}
        for method, rows in methods.items():
            n = len(rows)
            found = [r for r in rows if r]
            summary[goal][method] = {
                "n": n,
                "found_valid": len(found) / n if n else 0.0,
                "improved": sum(r["improved"] for r in found) / n if n else 0.0,
                "mean_points_gained": float(np.mean([r["points_gained"] for r in found])) if found else 0.0,
                "mean_exposure_cut": float(np.mean([r["exposure_cut"] for r in found])) if found else 0.0,
            }
    return summary


def nutriscore_agreement(off_path: str, nutrient_values: dict) -> tuple[float | None, int]:
    """How often our grade (from the product's real nutrients) equals OFF's `nutriscore_grade`."""
    import storage

    grades = dict(storage.connect().sql(f"""
        SELECT code, lower(nutriscore_grade) FROM '{off_path}' WHERE nutriscore_grade IN ('a','b','c','d','e','A','B','C','D','E')
    """).fetchall())
    same = total = 0
    for code, nut in nutrient_values.items():
        if code not in grades:
            continue
        points = nutriscore.from_nutrients(nut)
        if points is None:
            continue
        total += 1
        same += nutriscore.grade(points).lower() == grades[code]
    return (same / total if total else None), total


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--products", type=int, default=200)
    parser.add_argument("--budget", type=int, default=2000, help="evaluations per problem, for each method")
    parser.add_argument("--seed", type=int, default=prepare.SEED)
    parser.add_argument("--limit-products", type=int, default=0, help="smoke runs: load only the first N products")
    args = parser.parse_args(argv)

    import storage

    recipes = N.load_recipes(storage.path("clean", "ingredients.parquet"), args.limit_products)
    off_path = storage.path("clean", "off_spain.parquet")
    nutrient_values = N.load_nutrients(off_path, set(recipes))
    codes = sorted(c for c in recipes if c in nutrient_values)
    train = [c for c in codes if prepare.split_of(c, args.seed) == "train"]
    test = [c for c in codes if prepare.split_of(c, args.seed) == "test"]
    print(f"{len(recipes)} recipes, {len(codes)} with nutrients: train {len(train)}, test {len(test)}")

    train_recipes = {c: recipes[c] for c in train}
    tokens = N.vocabulary(train_recipes)
    profiles = N.fit_profiles([recipes[c] for c in train], [nutrient_values[c] for c in train], tokens)
    vocabulary = set(tokens) - {N.REST}
    pmi = C.compute_pmi(train_recipes, vocabulary)
    ctx = C.build_context(tokens, profiles, {}, {}, pmi)

    agreement, agreement_n = nutriscore_agreement(off_path, {c: nutrient_values[c] for c in codes})
    print(f"Nutri-Score grade from real nutrients = OFF's grade: {agreement} (n={agreement_n})")

    problems = pick_problems(test, recipes, ctx, args.products, args.seed)
    print(f"{len(problems)} test products, budget {args.budget} evaluations per method and goal")
    summary = summarize(run(recipes, ctx, problems, args.budget, args.seed))
    for goal, methods in summary.items():
        for method, s in methods.items():
            print(f"{goal:10s} {method:6s} improved {s['improved']:.0%} of {s['n']}, valid found {s['found_valid']:.0%}, "
                  f"points gained {s['mean_points_gained']:.2f}, exposure cut {s['mean_exposure_cut']:.1f} pp")
    log_mlflow(args, summary, agreement, len(problems))
    write_results(args, summary, agreement, agreement_n, len(problems))


def log_mlflow(args, summary, agreement, n_problems):
    import mlflow

    os.environ.setdefault("MLFLOW_ALLOW_FILE_STORE", "true")
    mlflow.set_tracking_uri(os.getenv("MLFLOW_TRACKING_URI", f"file:{ROOT / 'mlruns'}"))
    mlflow.set_experiment("optimizer")
    try:
        commit = subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True, cwd=ROOT).stdout
    except OSError:
        commit = ""
    with mlflow.start_run(run_name="optimizer-v0"):
        mlflow.set_tag("git_commit", commit.strip())
        mlflow.log_params({**vars(args), "n_problems": n_problems})
        if agreement is not None:
            mlflow.log_metric("nutriscore_grade_agreement_with_off", agreement)
        mlflow.log_metrics({f"{g}_{m}_{k}": v for g, ms in summary.items() for m, s in ms.items() for k, v in s.items() if k != "n"})


def write_results(args, summary, agreement, agreement_n, n_problems):
    if not RESULTS.exists():
        return
    both = summary["both"]
    cell = lambda goal, method: f"{summary[goal][method]['improved']:.0%}"  # noqa: E731
    row = (f"| C9 reformulation optimizer v0 | Reformulate a product to improve Nutri-Score and/or cut commodity exposure, "
           f"keeping its functions and a plausible recipe | {n_problems} held-out products (nutrient profiles and "
           f"plausibility fitted on train products only) | random search, same {args.budget} evaluations | "
           f"improved and valid: nutriscore {cell('nutriscore', 'random')}, exposure {cell('exposure', 'random')}, "
           f"both {cell('both', 'random')} | improved and valid: nutriscore {cell('nutriscore', 'ga')}, "
           f"exposure {cell('exposure', 'ga')}, both {cell('both', 'ga')}; mean gain with both goals "
           f"{both['ga']['mean_points_gained']:.1f} Nutri-Score points and {both['ga']['mean_exposure_cut']:.1f} pp exposure | "
           f"genetic algorithm (share shifts of up to 10 points + swaps from a hand-written substitution table); "
           f"constraints: C6 functions kept, pair-PMI plausibility (no C7 BERT, no C8 flavour in v0); Nutri-Score 2023 general "
           f"foods, grade agreement with OFF {agreement if agreement is None else format(agreement, '.0%')} (n={agreement_n}); "
           f"gains are inside the estimated-nutrition model |")
    kept = [line for line in RESULTS.read_text(encoding="utf-8").splitlines() if not line.startswith("| C9 ")]
    RESULTS.write_text("\n".join(kept).rstrip("\n") + "\n" + row + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
