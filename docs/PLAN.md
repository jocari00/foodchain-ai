# FoodChain AI — Project Plan

Hackathon project for the AI subject. Designed to be portable to AWS for the cloud subject later.

## Goal

Ship **all 10 AI components**, each with a **metric + baseline**, on top of a **core loop that always works**.

Budget: 6 people × 2 h/week × 7 weeks = **~84 person-hours** (12 team-hours/week). That is tight for 10 models, so the rules below are not optional.

## Rules

1. **v0 before v1.** Every model first ships a minimal version (≤4 person-hours) with a baseline + metric. Only then improve it.
2. **Tier 1 must work end to end by Week 4.** Tiers 2–3 never block it.
3. **Claude Code writes the boilerplate.** Humans spend their time on decisions, data and evaluation.
4. **Cut depth, not breadth.** A model that runs late stays at v0; it is not dropped.
5. **Code freeze end of Week 6.**

## Product

- **FoodChain Radar:** "cocoa +40%" → exposed products → estimated shelf-price impact → early warning from climate signals in producing regions.
- **Reformulation Copilot:** suggests reformulations that keep ingredient function and flavor, improve Nutri-Score, and cut cost and commodity risk.
- **LLM agent:** calls all models as tools and explains the results.

**Commodities in scope (Week 1 gate):** cocoa (lead demo), coffee, sugar, wheat, sunflower oil, all five, defined in `data/taxonomy/commodities.yaml`. Coverage and price-index quality per commodity in `docs/DATA_REPORT.md`; sunflower oil uses a derived retail index (approximate).
**Market:** products sold in Spain (Open Food Facts, filtered by country).

## Components

Tier 1 = core loop (must always work). Tier 2 = Copilot. Tier 3 = research depth.

| # | Component | Tier | v0 + metric | Owner |
|---|---|---|---|---|
| 1 | Ingredient → commodity linker | T1 | LLM labels 3–5k ingredients → fine-tuned multilingual sentence-transformer. F1 vs keyword baseline | Models |
| 2 | Ingredient % estimator | T1 | Regressor trained on products with declared %. MAE vs OFF estimate | Models |
| 5 | Price pass-through | T1 | Lagged regression World Bank prices → Eurostat HICP. MAE vs naive; 2024 cocoa backtest | Models |
| 10 | LLM agent | T1 | Tools: search / exposure / scenario. Task success on 20 scripted questions | Coders |
| 6 | Ingredient function classifier | T2 | Multi-label (sweetener, emulsifier, fat, thickener…). Macro F1 | Data |
| 8 | Flavor embeddings | T2 | Flavor-compound vectors (FlavorDB / FooDB). Known substitutes rank close | Data |
| 9 | Reformulation optimizer | T2 | Genetic algorithm over ingredient %: max Nutri-Score + flavor similarity, min cost + exposure, keep functions. % of outputs passing constraints vs random search | Coders |
| 7 | Ingredient BERT | T3 | Small MLM trained from scratch on OFF ingredient lists. Masked-token accuracy vs frequency baseline; later a plausibility score for #9 | Models |
| 3 | Knowledge graph + GNN | T3 | Link prediction for missing ingredient → commodity links. AUC vs embedding-similarity baseline | Models |
| 4 | Supply-shock detector | T3 | Climate anomalies in producing regions → bad-harvest probability (FAOSTAT). AUC vs climatology baseline; cocoa (Côte d'Ivoire, Ghana) first | Data |

## Team

| Pair | People | Owns |
|---|---|---|
| **Coders** | Juli, Jordi | Repo, API, front end, #10 agent, #9 optimizer |
| **Data** | Bosco, Martí | Ingestion, exposure table, #6 function classifier, #8 flavor embeddings, #4 shock detector |
| **Models** | Roger, Pol | #1 linker, #2 % estimator, #5 pass-through, #7 Ingredient BERT, #3 GNN, evaluation |

## Tech stack (free)

| Layer | Choice |
|---|---|
| Data | Python, DuckDB, Parquet |
| Training | Kaggle / Colab free GPUs, Hugging Face `transformers` + `sentence-transformers` |
| Classic ML | LightGBM, scikit-learn |
| Graph | PyTorch Geometric |
| Optimization | DEAP or a custom GA, Optuna |
| Experiments | MLflow (local) |
| Backend | FastAPI (Docker) |
| Front end | Next.js on Vercel (free tier) |
| LLM | Free tier (Gemini or Groq) for dev; Claude/Bedrock for the final demo if budget allows |
| Collaboration | GitHub (Issues + Project board), Claude Code with shared `.claude/` plugins and skills |

**Portability rule (for AWS later):** every storage path is a config value (`./data` locally → `s3://bucket` later). Ingestion, training, API and front end stay separate components.

## Data sources

| Source | Use |
|---|---|
| Open Food Facts (Parquet/CSV dump) | Products, ingredients, percentage estimates, nutrition, categories |
| World Bank Commodity Prices ("Pink Sheet"), monthly | Cocoa, coffee, sugar, wheat, oils |
| Eurostat HICP (ECOICOP sub-indices), monthly | Retail price indices per food category (Spain / EU) |
| FAOSTAT | Producing countries and yields per commodity (#4) |
| Climate data (Copernicus ERA5 / NOAA anomalies) | Temperature / precipitation anomalies in producing regions (#4) |
| FlavorDB / FooDB | Flavor compounds per ingredient (#8) |
| Nutri-Score public specification | Scoring function for the optimizer (#9) |

## Sprint plan (7 weeks)

Each person takes **one GitHub Issue per week, sized to ~2 h** with Claude Code. Weekly 15-min sync. Done = merged to `main` (+ a metric, for model tasks).

### Week 1 — Setup + data reality check
- **Coders:** repo skeleton (`/data`, `/models`, `/api`, `/web`), `CLAUDE.md`, shared plugins, FastAPI + Next.js hello world deployed.
- **Data:** download OFF, filter Spain → Parquet. Report: # products, # with ingredient percentages, # containing cocoa/coffee/sugar/wheat/sunflower oil.
- **Models:** define commodity taxonomy; hand-label 300 ingredients (test set); confirm the Eurostat chocolate index and World Bank cocoa series exist and overlap in time.
- 🚦 **Gate:** choose commodities in scope based on coverage.

### Week 2 — Building blocks
- #1 linker v0 (baseline: keyword matching; report F1).
- Ingest World Bank prices + Eurostat HICP → Parquet.
- Start labels for #6 function classifier.
- Agent skeleton (#10).

### Week 3 — Exposure
- Exposure table (product → ingredient → commodity).
- FAOSTAT + climate data ingestion.
- #2 % estimator v0, #5 pass-through v0.

### Week 4 — 🎯 Core loop live
- Core loop live on cocoa (Tier 1 end to end).
- #6 v0, flavor data ingestion, 2024 cocoa backtest + demo chart.
- Start #7 Ingredient BERT training on Kaggle.
- 🚦 **Milestone:** Tier 1 works end to end. Internal demo.

### Week 5 — Copilot
- #9 optimizer v0 + Copilot UI.
- #8 flavor embeddings v0, #4 shock detector v0.
- #7 evaluation; build the graph for #3.

### Week 6 — Integration + freeze
- All models exposed as agent tools.
- #9 uses #7 (plausibility) + #8 (flavor similarity).
- #3 GNN v0.
- Final `docs/RESULTS.md` (every model: metric + baseline).
- 🚦 **Code freeze end of Week 6.**

### Week 7 — Demo
- Everyone: demo script, slides (problem → live demo → models & metrics → business case → vision incl. AWS), rehearsal ×2. **No new features.**

## Risks

| Risk | Mitigation |
|---|---|
| 84 hours for 10 models | v0-first rule; cut depth, not breadth; Claude Code for boilerplate |
| Few products have ingredient percentages | Use OFF estimates as baseline; #2 trained on products with declared % |
| Price data too coarse (category, not product level) | Present it honestly: category pass-through × product exposure |
| Climate / yield join is hard | Cocoa only first (Côte d'Ivoire, Ghana) |
| Flavor data sparse | Fall back to LLM-generated flavor descriptors |
| Integration chaos | Every model is an API endpoint from its v0 |
| LLM API cost | Free tier in dev, cache agent responses, cap calls |

## AWS extension (cloud subject, later)

S3 data lake (Parquet) → Glue/Athena → scheduled ingestion with Lambda + EventBridge (live radar) → Step Functions pipeline → FastAPI on Lambda (container) or App Runner → Bedrock for the agent → IAM least privilege, CloudWatch, CDK/Terraform.
**Budget:** set AWS Budget alerts at $10 / $25 / $40 on day one; train outside AWS; no always-on resources; tear down when not demoing.
