#!/bin/bash
# One benchmark lane: a model on some question families with the same solver arguments, one family after another.
#   tomebench/lane.sh <lane> <model> <families, e.g. registry,cite,read> [solver args, e.g. -S backend=offline]
# Logs go to logs/tb/<lane>; console output to logs/console/tb_<lane>.txt. Needs the relay (cf_proxy.py) and the
# tool server of the back end (offline_toolserver.py :7910/:7911, toolserver.ts :7904 or open_toolserver.py :7902).
cd "$(dirname "$0")/.."
LANE=$1 M=$2 FAMS=$3; shift 3
for F in ${FAMS//,/ }; do
  S=find_all; [ "$F" = read ] && S=read_qa
  echo "== $(date -u +%FT%TZ) $LANE $F $M $*"
  ./run_eval.sh "$M" "tomebench/tasks.py@$F" "tomebench/agent.py@$S" "logs/tb/$LANE" "$@"
done >> "logs/console/tb_$LANE.txt" 2>&1
echo "== $(date -u +%FT%TZ) $LANE done" >> "logs/console/tb_$LANE.txt"
