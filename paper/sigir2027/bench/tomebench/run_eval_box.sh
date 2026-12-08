#!/bin/bash
# run_eval.sh for the app box (2026-11-29): the same inspect settings, but straight to Workers AI with the box's own
# token (~/bench/.env.cfai) instead of the laptop relay, and the box's venv.
#   tomebench/run_eval_box.sh <workers-ai model> <task> <solver> <log dir> [more inspect args]
cd "$(dirname "$0")/.."
set -a && . ./.env.cfai && set +a
export CLOUDFLARE_API_KEY="$CF_AI_TOKEN" CLOUDFLARE_BASE_URL=https://api.cloudflare.com/client/v4/accounts/YOUR_CF_ACCOUNT_ID/ai/v1
export OPENAI_API_KEY=unused   # AstaBench builds a GPT-4o client at import; it is never called
M=$1 T=$2 S=$3 LOG=$4; shift 4
venv/bin/inspect eval "$T" --solver "$S" --model "openai-api/cloudflare/$M" \
  --max-samples 5 --message-limit 90 --token-limit 1000000 --max-tokens 4000 --no-parallel-tool-calls \
  --timeout 7200 --attempt-timeout 300 --retry-on-error 3 --fail-on-error 0.2 --log-dir "$LOG" --display plain "$@" 2>&1 \
  | grep -vE "Warning|warn\(|DEPRECATED|Unexpected exception" | tail -10
