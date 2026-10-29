# Results

One row per final model (model-eval skill). Scores on held-out data only.

| Model | Task | Test set | Baseline | Baseline score | Our score | Notes |
|---|---|---|---|---|---|---|
| C5 pass-through (cocoa) v0 | Monthly % change of the Spanish retail index | 2024-01 → 2026-08 (32 months) | last change | MAE 0.99 pp | MAE 0.97 pp, direction 69% | distributed-lag OLS, L=12; 12-month impact of +40%: +2.1%; dynamic backtest +8% vs actual +32%; **used in scenarios** |
| C5 pass-through (coffee) v0 | Monthly % change of the Spanish retail index | 2024-01 → 2026-08 (32 months) | no commodity | MAE 1.09 pp | MAE 0.93 pp, direction 72% | distributed-lag OLS, L=12; 12-month impact of +40%: +1.8%; dynamic backtest +7% vs actual +21%; **used in scenarios** |
| C5 pass-through (sugar) v0 | Monthly % change of the Spanish retail index | 2024-01 → 2026-08 (32 months) | last change | MAE 0.84 pp | MAE 0.99 pp, direction 41% | distributed-lag OLS, L=0; 12-month impact of +40%: +7.9%; dynamic backtest +14% vs actual -22%; **not reliable: not used in scenarios** |
| C5 pass-through (sunflower_oil) v0 | Monthly % change of the Spanish retail index | 2024-01 → 2026-08 (32 months) | no commodity | MAE 0.96 pp | MAE 1.46 pp, direction 50% | distributed-lag OLS, L=3; 12-month impact of +40%: +27.2%; dynamic backtest +37% vs actual +19%; **not reliable: not used in scenarios** |
| C5 pass-through (wheat) v0 | Monthly % change of the Spanish retail index | 2024-01 → 2026-08 (32 months) | no change | MAE 0.17 pp | MAE 0.19 pp, direction 72% | distributed-lag OLS, L=0; 12-month impact of +40%: -0.3%; dynamic backtest +8% vs actual +2%; **not reliable: not used in scenarios** |
| C10 agent v0 | Answer buyer questions by calling our models as tools | 22 scripted questions (`models/agent/eval_questions.yaml`) | same LLM, no tools | content 36% | task success 82% (content 100%) | openai/gpt-oss-120b; numbers checked against our own tools; by kind: lookup 5/5, multi 5/5, refuse 1/3, scenario 4/6, scope 3/3; answers in the question's language: agent 68%, baseline 77% |
