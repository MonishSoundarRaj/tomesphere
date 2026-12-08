#!/bin/bash
# subset_lanes.sh for the app box (2026-11-29): the hosted re-run after PR #45/#46 and the PMC upload, so the laptop
# need not stay online. Same questions (the find-all subset and every reading question) and the same run_eval.sh
# settings, but straight to Workers AI with the box's own token (~/bench/.env.cfai) instead of the laptop relay.
#   tomebench/box_lanes.sh <lane> <backend> <max samples per task> [tasks]   e.g. tomebench/box_lanes.sh ds_hosted2 hosted 5
cd "$(dirname "$0")/.."
L=$1 B=$2 N=$3
M=@cf/deepseek-ai/deepseek-v4.1-flash-1017
set -a && . ./.env.cfai && set +a
export CLOUDFLARE_API_KEY="$CF_AI_TOKEN" CLOUDFLARE_BASE_URL=https://api.cloudflare.com/client/v4/accounts/YOUR_CF_ACCOUNT_ID/ai/v1
export OPENAI_API_KEY=unused   # AstaBench builds a GPT-4o client at import; it is never called
mkdir -p logs/console "logs/tb/$L"
for T in ${4:-registry cite read}; do
  ids=$(venv/bin/python tomebench/subset.py todo "$L" "$T")
  [ -z "$ids" ] && continue
  S=find_all; [ "$T" = read ] && S=read_qa
  echo "== $(date -u +%FT%TZ) $L $T on the box (tomebench/subset.py): $(echo "$ids" | tr ',' '\n' | grep -c .) questions" >> "logs/console/tb_$L.txt"
  venv/bin/inspect eval "tomebench/tasks.py@$T" --solver "tomebench/agent.py@$S" --model "openai-api/cloudflare/$M" \
    --max-samples "$N" --message-limit 90 --token-limit 1000000 --max-tokens 4000 --no-parallel-tool-calls \
    --timeout 7200 --attempt-timeout 300 --retry-on-error 3 --fail-on-error 0.2 --log-dir "logs/tb/$L" --display plain \
    -S "backend=$B" --sample-id "$ids" 2>&1 | grep -vE "Warning|warn\(|DEPRECATED|Unexpected exception" \
    >> "logs/console/tb_$L.txt" &
done
wait
echo "== $(date -u +%FT%TZ) $L box run done" >> "logs/console/tb_$L.txt"
