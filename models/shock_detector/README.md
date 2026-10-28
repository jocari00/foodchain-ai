# C4 — Supply-shock detector (v0): cocoa, Côte d'Ivoire + Ghana

Probability that next year's cocoa harvest is bad (production more than 10% below its trailing 5-year mean),
from signals known before the harvest. It feeds the early-warning alerts.

## Model
- Logistic regression on standardised features, strong regularisation (C = 0.3), balanced classes
  (`shock_features.py`, `train.py`). Deliberately simple: 86 country-years, 9 bad harvests.
- Features: El Niño index (Jul–Dec of the previous year, Jan–Mar of the year), Apr–Sep rainfall anomaly and
  temperature anomaly (previous and same year), last year's production anomaly.
- Data: `harvests.parquet`, `enso.parquet`, `climate.parquet` from `data/climate.py` (FAOSTAT, NOAA, NASA POWER).

## Evaluation (`model-eval` skill)
- **Rolling origin, never random:** for each year 2000–2024, train only on earlier years and predict that year.
  50 out-of-sample country-years, 6 bad harvests.
- Headline metric: AUC. Secondary: Brier score.

| | AUC |
|---|---|
| Climatology (base rate, the plan's baseline) | 0.49 |
| El Niño rule (higher index = more risk) | 0.49 |
| **Model** | **0.70** |
| Persistence (last harvest was bad = more risk) | **0.75** |

Brier score: model 0.095 vs climatology 0.108.

**Honest reading:** the model beats the plan's baseline and the El Niño rule, but **not persistence**: bad years
cluster (Ghana 2022–24), so "last year was bad" is a strong signal. Rainfall adds real information: a wetter
previous season raises the risk (the 2023 heavy rains and black-pod disease). With 6 bad years out of sample,
AUC moves a lot with one prediction: treat the scores as indicative.

## Forecast (outcome not yet published by FAOSTAT)
Probability of a bad **2025** harvest: **Côte d'Ivoire 21%, Ghana 59%** (final model trained on all known years).
2026 needs the 2026 rainfall season, not yet in the data.

## Use
```bash
python models/shock_detector/train.py     # seconds
```
Artifact (gitignored): `${MODELS_DIR}/shock_detector/artifacts/model.json` (coefficients, AUCs, forecast).

## Next (v1)
- Beat persistence: combine it with climate explicitly, add disaster data (EM-DAT, needs registration, #26).
- Cross-check NASA POWER rainfall against CHIRPS (possible drift around 2010, see `DATA_REPORT.md`).
- More producers (Nigeria, Cameroon, Ecuador) for more bad years to learn from.
