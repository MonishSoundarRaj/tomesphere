#!/bin/bash
# box_lanes.sh with Inspect's tool-output cap raised (2026-11-30). Inspect cuts a tool result over --max-tool-output
# (default 16 KiB) in the middle, keeping its first and last 8 KiB, so in every run the full texts an agent opened to
# confirm a citation and the long citation and reference lists lost their middle. This re-runs one task of a backend
# on the late subset (tomebench/subset.py) with a 64 KiB cap, to measure what the cut cost each tool set.
#   tomebench/box_cap_lanes.sh <lane> <backend> <task> <max samples> [ids; default: the subset ids the lane has not done]
cd "$(dirname "$0")/.."
L=$1 B=$2 T=$3 N=$4 ids=$5
M=@cf/deepseek-ai/deepseek-v4.1-flash-1017
set -a && . ./.env.cfai && set +a
export CLOUDFLARE_API_KEY="$CF_AI_TOKEN" CLOUDFLARE_BASE_URL=https://api.cloudflare.com/client/v4/accounts/YOUR_CF_ACCOUNT_ID/ai/v1
export OPENAI_API_KEY=unused   # AstaBench builds a GPT-4o client at import; it is never called
mkdir -p logs/console "logs/tb/$L"
[ -z "$ids" ] && ids=$(venv/bin/python tomebench/subset.py todo "$L" "$T")
[ -z "$ids" ] && exit 0
S=find_all; [ "$T" = read ] && S=read_qa
echo "== $(date -u +%FT%TZ) $L $T, tool-output cap 64 KiB, on the box: $(echo "$ids" | tr ',' '\n' | grep -c .) questions" >> "logs/console/tb_$L.txt"
venv/bin/inspect eval "tomebench/tasks.py@$T" --solver "tomebench/agent.py@$S" --model "openai-api/cloudflare/$M" \
  --max-samples "$N" --message-limit 90 --token-limit 1000000 --max-tokens 4000 --no-parallel-tool-calls \
  --timeout 7200 --attempt-timeout 300 --retry-on-error 3 --fail-on-error 0.2 --max-tool-output 65536 \
  --log-dir "logs/tb/$L" --display plain -S "backend=$B" --sample-id "$ids" 2>&1 \
  | grep -vE "Warning|warn\(|DEPRECATED|Unexpected exception" >> "logs/console/tb_$L.txt"
echo "== $(date -u +%FT%TZ) $L $T box run done" >> "logs/console/tb_$L.txt"
