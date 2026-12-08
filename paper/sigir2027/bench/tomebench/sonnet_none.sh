#!/bin/bash
# Claude Sonnet 5.5 with no tools on every question, in chunks of 100, stopping once the Claude key's spend
# (tomebench/claude_spend.py) reaches LIMIT dollars. Logs in logs/tb/so_none; console in logs/console/tb_so_none.txt.
cd "$(dirname "$0")/.."
LIMIT=${LIMIT:-3.2}
for fam in registry cite read; do
  ids=$(.venv/bin/python -c "import json; print('\n'.join(json.loads(l)['id'] for l in open('data/tomebench/$fam.jsonl')))")
  n=$(echo "$ids" | wc -l)
  for start in $(seq 1 100 "$n"); do
    spent=$(.venv/bin/python tomebench/claude_spend.py "$LIMIT" 2>/dev/null) || { echo "== stop: Claude spend \$$spent reached \$$LIMIT"; exit 0; }
    chunk=$(echo "$ids" | sed -n "${start},$((start + 99))p" | paste -sd, -)
    echo "== $(date -u +%FT%TZ) $fam questions $start-$((start + 99)), spent so far \$$spent"
    solver=find_all; [ "$fam" = read ] && solver=read_qa
    ./run_eval_anthropic.sh claude-sonnet-5-5 "tomebench/tasks.py@$fam" "tomebench/agent.py@$solver" logs/tb/so_none \
      -S tools=false --sample-id "$chunk" --max-samples 6
  done
done
echo "== done, spent \$$(.venv/bin/python tomebench/claude_spend.py 2>/dev/null)"
