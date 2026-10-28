# Results

One row per final model (model-eval skill). Scores on held-out data only.

| Model | Task | Test set | Baseline | Baseline score | Our score | Notes |
|---|---|---|---|---|---|---|
| C5 pass-through (cocoa) v0 | Monthly % change of the Spanish retail index | 2024-01 → 2026-08 (32 months) | last change | MAE 0.99 pp | MAE 0.97 pp, direction 69% | distributed-lag OLS, L=12; 12-month impact of +40%: +2.1%; dynamic backtest +8% vs actual +32%; **used in scenarios** |
| C5 pass-through (coffee) v0 | Monthly % change of the Spanish retail index | 2024-01 → 2026-08 (32 months) | no commodity | MAE 1.09 pp | MAE 0.93 pp, direction 72% | distributed-lag OLS, L=12; 12-month impact of +40%: +1.8%; dynamic backtest +7% vs actual +21%; **used in scenarios** |
| C5 pass-through (sugar) v0 | Monthly % change of the Spanish retail index | 2024-01 → 2026-08 (32 months) | last change | MAE 0.84 pp | MAE 0.99 pp, direction 41% | distributed-lag OLS, L=0; 12-month impact of +40%: +7.9%; dynamic backtest +14% vs actual -22%; **not reliable: not used in scenarios** |
| C5 pass-through (sunflower_oil) v0 | Monthly % change of the Spanish retail index | 2024-01 → 2026-08 (32 months) | no commodity | MAE 0.96 pp | MAE 1.46 pp, direction 50% | distributed-lag OLS, L=3; 12-month impact of +40%: +27.2%; dynamic backtest +37% vs actual +19%; **not reliable: not used in scenarios** |
| C5 pass-through (wheat) v0 | Monthly % change of the Spanish retail index | 2024-01 → 2026-08 (32 months) | no change | MAE 0.17 pp | MAE 0.19 pp, direction 72% | distributed-lag OLS, L=0; 12-month impact of +40%: -0.3%; dynamic backtest +8% vs actual +2%; **not reliable: not used in scenarios** |
| C2 % estimator v0 | % of the product a top-level ingredient represents | 12,130 declared ingredients in 5,336 held-out products (`models/pct_estimator/test_codes.txt`) | position rule | MAE 9.29 pp | MAE 6.91 pp, 62% within 5 pp | gradient-boosted trees on position, ingredient, category, nutrition; never sees declared % or OFF's estimate (OFF's estimate is computed from the declared values, so it is not a fair baseline) |
| C4 shock detector v0 | Bad cocoa harvest next year (CIV, GHA) | rolling origin 2000–2024: 50 country-years, 6 bad | persistence | AUC 0.75 | AUC 0.70 | logistic regression on El Niño, rainfall, temperature, last harvest; tiny sample (few bad years, clustered): treat as indicative |
