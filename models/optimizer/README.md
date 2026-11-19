# Reformulation optimizer (C9) v0: the engine of the Copilot

Given a product and a goal (better Nutri-Score, less exposure to a commodity, or both), propose reformulated recipes that
**keep the functions** of the original ingredients, stay **plausible**, and **improve the goal**. A genetic algorithm
searches the recipes; the Copilot UI calls it through `POST /copilot/reformulate` (`api/copilot.py`).

## How it works
| Piece | File | What it does |
|---|---|---|
| Nutri-Score 2023 | `nutriscore.py` | General-foods algorithm from nutrients per 100 g. Written from the public spec, **checked against OFF's own grade** (`evaluate.py` prints the agreement). Beverage and fats/oils variants: not in v0. |
| Nutrition of any recipe | `nutrients.py` | Per-ingredient nutrient profiles by non-negative least squares over OFF products (nutrient ~ sum of share x profile). Held-out error vs a mean baseline, and grade agreement, printed by `python models/optimizer/nutrients.py`. |
| Constraints | `recipe.py` | C6 functions of the original stay covered; plausibility (mean ingredient-pair PMI from OFF) no worse than the original by more than 0.5 bit; shares move by at most 10 points; swapped-in ingredients must have a profile. |
| Search | `ga.py` | Moves: shift points between ingredients, swap for a substitute (`substitutions.yaml`, hand-written). Plain-Python GA, fixed seed, and a random-search baseline with the same budget. |
| Tables | `context.py` | Builds the optimizer context from `features/ingredient_nutrients`, `ingredient_pairs`, `ingredient_tokens` (and the C6 `ingredient_functions`). No torch or scipy at serving time. |
| Evaluation | `evaluate.py` | GA vs random search on held-out products: % of products with a valid reformulation that really improves the goal. |

## Results (full data, run by Jordi's Claude Code; held-out products, CPU)
- **Nutrient model** (52,602 recipes; 4,945 held-out products, 1,015 tokens), MAE against a mean baseline: energy 84 vs 172 kcal, fat 6.6 vs 13.2 g, saturated fat 2.6 vs 5.2 g, carbohydrates 12.4 vs 26.7 g, sugars 5.8 vs 13.3 g, fibre 2.1 vs 3.4 g, protein 3.8 vs 6.4 g, **salt 1.72 vs 1.79 g (barely better)**. The Nutri-Score grade from estimated nutrients equals the grade from real nutrients **only 45% of the time**.
- **Nutri-Score implementation:** agrees with OFF's own grade 74.5% (n=28,891).
- **GA vs random search** (200 products, 2,000 evaluations each): valid improved outputs 94% vs 92% (Nutri-Score goal), 97% vs 98% (exposure), 97% vs 97% (both): **no real difference in pass rate**. Gain: +7.95 vs +5.88 Nutri-Score points (Nutri-Score goal), +9.87 vs +6.69 points and 9.4 vs 7.0 pp exposure cut (both goals). On the exposure goal the GA adds nothing: the swap table does the work.
- **How to read it:** gains are inside the estimated-nutrition model, so show a direction and a relative gain, not a new letter grade.

## What v0 does NOT do (said in every API answer)
- **Nutrition is estimated**, not measured: "points gained" is a difference between two estimates.
- **No C7 Ingredient BERT score:** the API Lambda has no torch, so plausibility is ingredient co-occurrence (PMI). A BERT scorer fits the same slot (`recipe.plausibility`) once its scores can be precomputed.
- **No C8 flavour check** until C8 is merged (the API answer says `flavour_checked: false`).
- The substitution table is a judgement call; no cost or price objective; a proposal is a suggestion to test.

## Run
```bash
python models/optimizer/nutrients.py      # profiles -> features/ingredient_nutrients.parquet (+ held-out report)
python models/optimizer/context.py        # pairs + tokens -> features/ingredient_pairs / ingredient_tokens
python models/optimizer/evaluate.py       # GA vs random search on held-out products, MLflow, RESULTS.md row
```
Needs `clean/ingredients.parquet`, `clean/off_spain.parquet`, and (for the best function labels) the C6 table
`features/ingredient_functions.parquet`. Upload the three new tables with the other features for the API.