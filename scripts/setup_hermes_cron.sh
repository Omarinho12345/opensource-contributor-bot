#!/usr/bin/env bash
# Installs the daily Hermes cron for the contributor bot.
# Scout runs daily at 09:00 (fast, <3 min), then launches the detached 2h runner.
# Usage: bash scripts/setup_hermes_cron.sh [--budget 120] [--time "every day at 9am"]
set -euo pipefail
BUDGET=120
WHEN="every day at 9am"
while [[ $# -gt 0 ]]; do
  case "$1" in
    --budget) BUDGET="$2"; shift 2;;
    --time) WHEN="$2"; shift 2;;
    *) echo "Unknown arg: $1"; exit 1;;
  esac
done
cd "$(dirname "$0")/.."
PROMPT="$(cat agent/prompts/scout.md)"
echo "Creating Hermes cron: WHEN='$WHEN' BUDGET=$BUDGET"
hermes cron add --schedule "$WHEN" \
  --name "opensource-scout" \
  --workdir "$(pwd)" \
  --continuity \
  -q "$PROMPT (Daily budget for the detached runner: python agent/run_daily.py --budget-minutes $BUDGET)"
echo "Done. Verify with: hermes cron list"
