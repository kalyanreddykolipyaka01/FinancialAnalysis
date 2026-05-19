#!/usr/bin/env bash
set -euo pipefail

TASK=${1:-"Use fundamentals, market prices, and news headlines to summarize whether AAPL looks financially resilient."}
TICKER=${2:-AAPL}

docker compose run --rm agent \
  python -m agent_platform.cli run \
    --ticker "$TICKER" \
    --task "$TASK"
