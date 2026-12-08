#!/bin/bash
# Run the questions a lane has not finished (tomebench/subset.py): the find-all subset and every reading question,
# the three tasks (or the ones named) side by side.
#   tomebench/subset_lanes.sh <lane> <backend> <max samples per task> [tasks]   e.g. tomebench/subset_lanes.sh ds_s2 s2 3
cd "$(dirname "$0")/.."
L=$1 B=$2 N=$3
M=@cf/deepseek-ai/deepseek-v4.1-flash-1017
for T in ${4:-registry cite read}; do
  ids=$(.venv/bin/python tomebench/subset.py todo "$L" "$T")
  [ -z "$ids" ] && continue
  S=find_all; [ "$T" = read ] && S=read_qa
  echo "== $(date -u +%FT%TZ) $L $T (tomebench/subset.py): $(echo "$ids" | tr ',' '\n' | grep -c .) questions" >> "logs/console/tb_$L.txt"
  ./run_eval.sh "$M" "tomebench/tasks.py@$T" "tomebench/agent.py@$S" "logs/tb/$L" -S "backend=$B" \
    --sample-id "$ids" --max-samples "$N" >> "logs/console/tb_$L.txt" 2>&1 &
done
wait
echo "== $(date -u +%FT%TZ) $L subset done" >> "logs/console/tb_$L.txt"
