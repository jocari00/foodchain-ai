# FoodChain AI

[![CI](https://github.com/jocari00/foodchain-ai/actions/workflows/ci.yml/badge.svg)](https://github.com/jocari00/foodchain-ai/actions/workflows/ci.yml)

Maps supermarket products to their exposure to global commodity shocks, predicts shelf-price impact, and suggests less-exposed substitutes. Plan: [docs/PLAN.md](docs/PLAN.md).

## Run the demo

**Live (AWS):** https://snysfaipidvnoph7m642gdbdsu0gaegi.lambda-url.us-east-1.on.aws/es (or `/en`), `?tour=1` for the
guided tour. It runs in an AWS Academy Learner Lab, so it only answers while a lab session is open (otherwise HTTP 502).
The first request after idle can take 10–17 s (cold start).

**Locally** (Python 3.11, Node 22; the Open Food Facts download is a few GB):

```bash
pip install -r requirements.txt
cp .env.example .env            # set DATA_DIR and MODELS_DIR (e.g. ./data and ./models); an LLM key only for the chat
python data/off_spain.py && python data/ingredients.py && python data/exposure.py
python data/hicp.py && python data/commodity_prices.py && python models/passthrough/train.py
uvicorn api.main:app --port 8000                     # API on http://localhost:8000
cd web && npm install && npm run dev                 # web app on http://localhost:3000 (API_URL defaults to :8000)
```

The same API and web app as on Lambda, in Docker: see `infra/README.md` ("Check it without an AWS account").

**Smoke test** (the demo path with one product: search "nutella" → its exposure → "cocoa +40%" → substitutes):

```bash
python scripts/smoke_test.py http://localhost:8000    # or the API URL that infra/deploy.sh prints
```

## Teammate setup (once, ~10 min)

1. Install Claude Code: see https://code.claude.com/docs (then run `claude` once and log in).
2. Clone the repo and enter it:
   ```bash
   git clone <repo-url> && cd foodchain-ai
   ```
3. Install the shared plugins:
   ```bash
   bash scripts/setup-claude.sh
   ```
4. Copy the env file: `cp .env.example .env` (ask Jordi for keys — never commit them).
5. Start Claude Code in the repo: `claude`. Check:
   - `/plugin` → **Installed** tab lists the plugins
   - `/skills` lists `off-data`, `model-eval`, `commodity-mapping`

## How we work
- Pick your GitHub Issue for the week (sized to ~2 h).
- In Claude Code: *"Read docs/PLAN.md and work on issue #N"*.
- For anything non-trivial, let it plan first (superpowers brainstorm / `/feature-dev:feature-dev`).
- Before merging: `/code-review`, then `/commit-commands:commit-push-pr`.
- End of session: *"Update CLAUDE.md with what we learned today"* (the claude-md-management plugin handles it; type `/claude-md-management:` to see its commands).

## Where things live
| Path | What |
|---|---|
| `CLAUDE.md` | Project memory Claude Code reads every session |
| `docs/PLAN.md` | Scope, sprints, stack |
| `docs/RESULTS.md` | Model results table (for the slides) |
| `docs/ARCHITECTURE.md` | AWS architecture: diagrams of every resource and how it works |
| `docs/DATA_REPORT.md` | Data coverage numbers |
| `.claude/settings.json` | Shared plugins (committed) |
| `.claude/settings.local.json` | Your personal settings (gitignored) |
| `.claude/skills/` | Our project skills |
| `data/`, `models/`, `api/`, `web/`, `notebooks/` | Code |
