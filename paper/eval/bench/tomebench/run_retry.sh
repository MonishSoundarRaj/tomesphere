#!/bin/bash
# Resume an interrupted inspect run (keeps its finished samples) on Workers AI through the local relay.
#   ./tomebench/run_retry.sh <log.eval> [more inspect args, e.g. --max-samples 4]
cd "$(dirname "$0")/.."
export CLOUDFLARE_API_KEY=via-relay CLOUDFLARE_BASE_URL=http://127.0.0.1:7901/client/v4/accounts/YOUR_CF_ACCOUNT_ID/ai/v1
export OPENAI_API_KEY=unused
LOG=$1; shift
.venv/bin/inspect eval-retry "$LOG" --log-dir "$(dirname "$LOG")" --max-connections 10 --timeout 300 --retry-on-error 3 \
  --fail-on-error 0.2 --display plain "$@" 2>&1 | grep -vE "Warning|warn\(|DEPRECATED|Unexpected exception" | tail -10
