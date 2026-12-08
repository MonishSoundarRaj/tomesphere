#!/bin/bash
# One inspect run on Workers AI through the local relay.
#   ./run_eval.sh <workers-ai model> <task> <solver> <log dir> [more inspect args, e.g. -S tools=false -S cutoff=...]
cd "$(dirname "$0")"
export CLOUDFLARE_API_KEY=via-relay CLOUDFLARE_BASE_URL=http://127.0.0.1:7901/client/v4/accounts/YOUR_CF_ACCOUNT_ID/ai/v1
export OPENAI_API_KEY=unused   # AstaBench builds a GPT-4o client at import; it is never called
M=$1 T=$2 S=$3 LOG=$4; shift 4
# --timeout spans a call's retries: at 300 s, waits on Workers AI's per-minute limit (429) failed the call, and with it
# the question, which then restarted from scratch (2026-11-28: 62 such restarts against 4 finished questions in one run).
.venv/bin/inspect eval "$T" --solver "$S" --model "openai-api/cloudflare/$M" \
  --max-samples 5 --message-limit 90 --token-limit 1000000 --max-tokens 4000 --no-parallel-tool-calls \
  --timeout 7200 --attempt-timeout 300 --retry-on-error 3 --fail-on-error 0.2 --log-dir "$LOG" --display plain "$@" 2>&1 \
  | grep -vE "Warning|warn\(|DEPRECATED|Unexpected exception" | tail -10
