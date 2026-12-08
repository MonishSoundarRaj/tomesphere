#!/bin/bash
# DeepSeek V4.1 Flash (the same 1017 snapshot as the Workers AI runs) on DeepInfra, with Inspect's tool-output cap
# raised to 64 KiB (2026-12-01): the find-all rerun without the cut, after the Workers AI credits ended. Same agent,
# tasks and limits as run_eval.sh; runs on the laptop (.venv) or the app box (venv), key in .env.deepinfra.
#   tomebench/di_lanes.sh <lane> <backend> <task> <max samples> <ids>
cd "$(dirname "$0")/.."
L=$1 B=$2 T=$3 N=$4 ids=$5
M=deepseek-ai/DeepSeek-V4.1-Flash-1017
V=.venv; [ -d "$V" ] || V=venv
set -a && . ./.env.deepinfra && set +a
export DEEPINFRA_BASE_URL=https://api.deepinfra.com/v1/openai
export OPENAI_API_KEY=unused   # AstaBench builds a GPT-4o client at import; it is never called
mkdir -p logs/console "logs/tb/$L"
S=find_all; [ "$T" = read ] && S=read_qa
echo "== $(date -u +%FT%TZ) $L $T on DeepInfra ($M), tool-output cap 64 KiB: $(echo "$ids" | tr ',' '\n' | grep -c .) questions" >> "logs/console/tb_$L.txt"
$V/bin/inspect eval "tomebench/tasks.py@$T" --solver "tomebench/agent.py@$S" --model "openai-api/deepinfra/$M" \
  --max-samples "$N" --message-limit 90 --token-limit 1000000 --max-tokens 4000 --no-parallel-tool-calls \
  --timeout 7200 --attempt-timeout 300 --retry-on-error 3 --fail-on-error 0.2 --max-tool-output 65536 \
  --log-dir "logs/tb/$L" --display plain -S "backend=$B" --sample-id "$ids" 2>&1 \
  | grep -vE "Warning|warn\(|DEPRECATED|Unexpected exception" >> "logs/console/tb_$L.txt"
echo "== $(date -u +%FT%TZ) $L $T done" >> "logs/console/tb_$L.txt"
