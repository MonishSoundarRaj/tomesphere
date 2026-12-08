#!/bin/bash
# Claude Sonnet 5.5: rerun the Europe PMC questions whose search returned papers for an empty date range
# (tomebench/window_rerun.py), on the fixed servers, in chunks of 5, stopping once the Claude key's spend
# (tomebench/claude_spend.py) reaches LIMIT. The key had about $9.39 left (2026-11-26: $100 loaded, $90.61 spent);
# LIMIT is $7 over the spend at the start, and a chunk of 5 has never cost more than $1.76.
cd "$(dirname "$0")/.."
export OPEN_TOOLS=${OPEN_TOOLS:-http://127.0.0.1:7916} OPEN_CIT_TOOLS=${OPEN_CIT_TOOLS:-http://127.0.0.1:7917}
start=$(.venv/bin/python tomebench/claude_spend.py)
LIMIT=${LIMIT:-$(python3 -c "print(round($start + 7.0, 2))")}
echo "== $(date -u +%FT%TZ) start: Claude spend \$$start, limit \$$LIMIT"
for job in "so_open registry open" "so_openc cite open_cit"; do
  set -- $job
  lane=$1 fam=$2 backend=$3
  list=$(.venv/bin/python -c "import sys; sys.path.insert(0, 'tomebench'); from window_rerun import affected; print('\n'.join(affected('$lane', '$fam')))")
  [ -z "$list" ] && continue
  echo "$list" > "logs/diag/window_rerun_claude_${lane}_${fam}.txt"
  n=$(echo "$list" | wc -l)
  for s in $(seq 1 5 "$n"); do
    spent=$(.venv/bin/python tomebench/claude_spend.py "$LIMIT" 2>/dev/null) || { echo "== stop: Claude spend \$$spent reached \$$LIMIT"; exit 0; }
    chunk=$(echo "$list" | sed -n "${s},$((s + 4))p" | paste -sd, -)
    echo "== $(date -u +%FT%TZ) $lane $fam questions $s-$((s + 4)) of $n, spent so far \$$spent"
    ./run_eval_anthropic.sh claude-sonnet-5-5 "tomebench/tasks.py@$fam" tomebench/agent.py@find_all "logs/tb/$lane" \
      --sample-id "$chunk" --max-samples 5 -S backend=$backend
  done
done
echo "== done, spent \$$(.venv/bin/python tomebench/claude_spend.py 2>/dev/null)"
