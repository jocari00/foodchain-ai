# FoodChain AI

[![CI](https://github.com/jocari00/foodchain-ai/actions/workflows/ci.yml/badge.svg)](https://github.com/jocari00/foodchain-ai/actions/workflows/ci.yml)

Maps supermarket products to their exposure to global commodity shocks, predicts shelf-price impact, and suggests less-exposed substitutes. Plan: [docs/PLAN.md](docs/PLAN.md).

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
