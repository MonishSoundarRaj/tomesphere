#!/bin/bash
# Reading rerun of 2026-11-29: get_full_text now takes an offset in the offline tools and the Europe PMC wrapper, as
# it does in the hosted tools. Inspect caps a tool result at 16 KiB, so before this an agent saw only the first ~16K
# characters of a paper (the runs before are kept in logs/tb_read16k). Every reading question of one lane, with up to
# two more passes for questions that ended in an error.
#   tomebench/read_rerun.sh <lane> <model> [solver args, e.g. -S backend=offline_fta]
# On the app box: RUN=tomebench/run_eval_box.sh PY=venv/bin/python tomebench/read_rerun.sh ...
cd "$(dirname "$0")/.."
L=$1 M=$2; shift 2
RUN=${RUN:-./run_eval.sh} PY=${PY:-.venv/bin/python}
for pass in 1 2 3; do
  ids=$($PY tomebench/subset.py todo "$L" read)
  [ -z "$ids" ] && break
  echo "== $(date -u +%FT%TZ) $L read rerun (offset) pass $pass: $(echo "$ids" | tr ',' '\n' | grep -c .) questions $M $*" >> "logs/console/tb_$L.txt"
  $RUN "$M" tomebench/tasks.py@read tomebench/agent.py@read_qa "logs/tb/$L" "$@" --sample-id "$ids" --max-samples 4 \
    >> "logs/console/tb_$L.txt" 2>&1
done
echo "== $(date -u +%FT%TZ) $L read rerun done" >> "logs/console/tb_$L.txt"
