# FoodChain AI

AI that maps supermarket products (Open Food Facts, Spain) to their exposure to global commodity shocks, predicts shelf-price impact, and suggests less-exposed substitutes. Hackathon project for an AI course (7 weeks, 6 people, ~2 h/person/week).

Full plan, scope and sprints: @docs/PLAN.md

## Scope
- 10 AI components in 3 tiers (see docs/PLAN.md).
- Tier 1 is the core loop ("cocoa +40%" → exposed products → price impact, explained by the LLM agent) and must always work.
- Tiers 2–3 must never break Tier 1.
- Every model ships a v0 with baseline + metric before any v1.

## Repo layout
- `data/` — ingestion scripts + Parquet outputs (`data/raw`, `data/clean`, `data/features`). Large files are gitignored.
- `notebooks/` — exploration only. Anything reused moves into `data/` or `models/`.
- `models/` — training + evaluation code, one folder per model (`linker/`, `passthrough/`, `substitutes/`).
- `api/` — FastAPI app. Each model is exposed as an endpoint; the agent calls these as tools.
- `web/` — Next.js front end.
- `docs/` — plan, evaluation results, demo script.

## Stack
Python 3.11, DuckDB + Parquet, Hugging Face transformers / sentence-transformers, LightGBM, scikit-learn, MLflow (local), FastAPI, Next.js (TypeScript), Docker. Training runs on Kaggle/Colab, not locally.

## Rules
- **Scope is fixed by docs/PLAN.md.** Do not add features outside the current sprint without asking.
- **Storage paths come from config** (`DATA_DIR`, `MODELS_DIR` env vars), never hardcoded — the project must move to S3 later.
- **Every model has a baseline and a metric**, logged to MLflow and summarized in `docs/RESULTS.md`. Use the `model-eval` skill.
- Work with Open Food Facts data → use the `off-data` skill. Mapping ingredients to commodities → use the `commodity-mapping` skill.
- Never commit data files, model weights, `.env` or API keys.
- Small PRs, one GitHub Issue each. Branch name: `<name>/<issue-number>-short-desc`.
- Prefer simple, readable code over clever code: teammates with little time must understand it quickly.

## Team
- Coders (api, web, agent, deploy): Juli, Jordi
- Data (ingestion, joins, quality): Bosco, Martí
- Models (linker, pass-through, substitutes, eval): Roger, Pol

## Commands
<!-- Fill in as the repo grows -->
- Install Python deps: `pip install -r requirements.txt`
- Run API: `uvicorn api.main:app --reload`
- Run web: `cd web && npm run dev`
