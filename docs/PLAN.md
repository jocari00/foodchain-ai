# FoodChain AI — Project Plan

Hackathon project for the AI subject. Designed to be portable to AWS for the cloud subject later.

## Reality check: budget

6 people × 2 h/week × 7 weeks = **~84 person-hours total** (12 team-hours/week).
That is small. The plan below cuts the original 10-model vision to **one end-to-end loop that works live**. Everything else is "vision" on the slides.

## Scope

**Core loop (must work in the demo):**
> "Cocoa price +40%" → which supermarket products are exposed, by how much, the estimated shelf-price impact, and less-exposed substitutes — explained by an AI agent.

**Commodities in scope:** cocoa first, then 2–4 more if time allows (coffee, sugar, wheat, sunflower oil). Decided at the end of Week 1.
**Market:** products sold in Spain (Open Food Facts, filtered by country).

| # | Feature | Status | Notes |
|---|---|---|---|
| 1 | Ingredient → commodity linker | **Must** | LLM labels 3–5k ingredients → fine-tune small multilingual model. Eval: F1 on 300 hand-labeled ingredients. |
| 2 | Ingredient percentages | **Must (simplified)** | Use OFF's own percentage estimates as baseline. Training our own model = stretch. |
| 5 | Price pass-through model | **Must** | Commodity prices (World Bank) → category retail price indices (Eurostat HICP, e.g. chocolate). Lagged regression vs LightGBM. Backtest on 2024 cocoa spike. |
| — | Substitute finder (Copilot-lite) | **Must** | Same category, similar nutrition, lower commodity exposure. Product embeddings + ranking. |
| 10 | LLM agent with tools | **Must** | Calls our models as tools: search, exposure, scenario, substitutes. |
| 6 | Ingredient function classifier | Stretch | Enables "why is this a valid substitute" |
| 7 | Ingredient BERT | Stretch | Only if Models pair is ahead |
| 3, 4, 8, 9 | GNN, shock detection, flavor embeddings, reformulation optimizer | Slides only | Future work |

## Team

| Pair | People | Owns |
|---|---|---|
| **Coders** | Juli, Jordi | Repo, FastAPI backend, Next.js front end, LLM agent, deployment |
| **Data** | Bosco, Martí | Ingestion of OFF / prices / indices, joins, data quality, exposure table |
| **Models** | Roger, Pol | Linker, pass-through model, substitute ranking, evaluation (MLflow) |

## Tech stack (free)

| Layer | Choice |
|---|---|
| Data | Python, DuckDB, Parquet |
| Training | Kaggle / Colab free GPUs, Hugging Face `transformers` + `sentence-transformers` |
| Classic ML | LightGBM, scikit-learn |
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
| FAOSTAT (stretch) | Producing countries per commodity |

## Sprint plan (7 weeks)

Each person takes **one GitHub Issue per week, sized to ~2 h** with Claude Code. Weekly 15-min sync. Done = merged to `main` (+ a metric, for model tasks).

### Week 1 — Setup + data reality check
- **Coders:** repo skeleton (`/data`, `/models`, `/api`, `/web`), `CLAUDE.md`, shared plugins, FastAPI + Next.js hello world deployed.
- **Data:** download OFF, filter Spain → Parquet. Report: # products, # with ingredient percentages, # containing cocoa/coffee/sugar/wheat/sunflower oil.
- **Models:** define commodity taxonomy; hand-label 300 ingredients (test set); confirm the Eurostat chocolate index and World Bank cocoa series exist and overlap in time.
- 🚦 **Gate:** choose commodities in scope based on coverage.

### Week 2 — Building blocks
- **Coders:** product search + product detail page (ingredients, category).
- **Data:** ingest World Bank prices + Eurostat indices → Parquet.
- **Models:** linker v0 (LLM-labeled training set + fine-tuned embedding model). Baseline: keyword matching. Report F1.

### Week 3 — Exposure
- **Coders:** product page shows commodity exposure (% of product per commodity).
- **Data:** join product → ingredient → commodity → exposure table.
- **Models:** pass-through model v0 (lagged regression); baseline vs LightGBM.

### Week 4 — 🎯 End-to-end MVP
- **Coders:** scenario UI ("cocoa +X%") → list of affected products with estimated price impact.
- **Data:** data quality fixes, edge cases (missing percentages, duplicates).
- **Models:** 2024 cocoa backtest + the chart for the demo.
- 🚦 **Milestone:** full loop works on cocoa. Internal demo.

### Week 5 — Substitutes + agent
- **Coders:** LLM agent with tools (search, exposure, scenario, substitutes) + chat UI.
- **Data:** product features for substitution (category, nutrition, exposure).
- **Models:** substitute finder (embeddings + ranking); evaluate on a small hand-checked set.

### Week 6 — Polish + stretch
- **Coders:** UI polish, demo flow, deployment hardening.
- **Data:** add remaining commodities if coverage allows.
- **Models:** final evaluation table (every model: metric + baseline); stretch goal if ahead (function classifier).
- 🚦 **Code freeze end of Week 6.**

### Week 7 — Demo
- Everyone: demo script, slides (problem → live demo → models & metrics → business case → vision incl. Copilot + AWS), rehearsal ×2. **No new features.**

## Risks

| Risk | Mitigation |
|---|---|
| 2 h/week is too little | Strict scope; Claude Code for boilerplate; cut commodities before cutting the core loop |
| Few products have ingredient percentages | Use OFF estimates; validate on products that declare cocoa % |
| Price data too coarse (category, not product level) | Present it honestly: category pass-through × product exposure |
| LLM API cost | Free tier in dev, cache agent responses, cap calls |

## AWS extension (cloud subject, later)

S3 data lake (Parquet) → Glue/Athena → scheduled ingestion with Lambda + EventBridge (live radar) → Step Functions pipeline → FastAPI on Lambda (container) or App Runner → Bedrock for the agent → IAM least privilege, CloudWatch, CDK/Terraform.
**Budget:** set AWS Budget alerts at $10 / $25 / $40 on day one; train outside AWS; no always-on resources; tear down when not demoing.
