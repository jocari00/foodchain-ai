#!/usr/bin/env bash
# One-time Claude Code setup for each teammate. Run from the repo root:
#   bash scripts/setup-claude.sh
set -e

claude plugin marketplace add anthropics/claude-plugins-official || true

PLUGINS=(
  superpowers
  feature-dev
  claude-md-management
  commit-commands
  huggingface-skills
  mlflow
  duckdb-skills
  pyright-lsp
  context7
  frontend-design
  typescript-lsp
  playwright
)

for p in "${PLUGINS[@]}"; do
  echo "Installing $p..."
  claude plugin install "$p@claude-plugins-official" --scope project
done

echo ""
echo "Done. Start Claude Code with: claude"
echo "Check with /plugin (Installed tab) and /skills"
