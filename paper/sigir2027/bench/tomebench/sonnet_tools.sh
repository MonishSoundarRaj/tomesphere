#!/bin/bash
# Claude Sonnet 5.5 with tools, in chunks of 50 questions, stopping once the Claude key's spend
# (tomebench/claude_spend.py, over every Claude log) reaches LIMIT dollars. Questions already answered in a lane's
# logs are skipped, so a stopped stream picks up where it left off. Both back ends get the same questions, in the same
# order: the 278 registry questions kept in gold v3 (tomebench/gold_v3.py), the 100 biomedical cite questions (data/tomebench/cite_bio_ids.txt), read 1-100.
#   tomebench/sonnet_tools.sh fta    # our tools with full-text search (:7913), logs/tb/so_fta; also the read
#                                    # questions 201-300 with no tools (logs/tb/so_none) that sonnet_none.sh left; then,
#                                    # once the Europe PMC stream is done (so the matched set comes first), the 100
#                                    # arXiv cite questions, which Europe PMC does not cover, and the rest of read
#   tomebench/sonnet_tools.sh open   # Europe PMC: registry on :7902 (logs/tb/so_open), cite and read with the
#                                    # citation tools on :7906 (logs/tb/so_openc), as for the Workers AI models
cd "$(dirname "$0")/.."
LIMIT=${LIMIT:-87.2}  # $3.20 spent on the first key + $84 of the $90 on the second, leaving room for running chunks
ids() { .venv/bin/python -c "import json; print('\n'.join(json.loads(l)['id'] for l in open('data/tomebench/$1.jsonl')))"; }
todo() {  # lane family "ids, one per line" -> those without an answered sample in logs/tb/<lane>
  .venv/bin/python - "$@" <<'EOF'
import glob, sys
from inspect_ai.log import read_eval_log
lane, fam, ids = sys.argv[1], sys.argv[2], sys.argv[3].split()
done = {str(s.id) for p in glob.glob(f"logs/tb/{lane}/*_{fam}_*.eval") for s in read_eval_log(p).samples or [] if not s.error}
print("\n".join(i for i in ids if i not in done))
EOF
}
run() {  # lane family "ids, one per line" [more inspect args]
  local lane=$1 fam=$2 list n solver spent chunk
  list=$(todo "$1" "$2" "$3"); shift 3
  [ -z "$list" ] && return
  n=$(echo "$list" | wc -l)
  solver=find_all; [ "$fam" = read ] && solver=read_qa
  for start in $(seq 1 50 "$n"); do
    spent=$(.venv/bin/python tomebench/claude_spend.py "$LIMIT" 2>/dev/null) || { echo "== stop: Claude spend \$$spent reached \$$LIMIT"; exit 0; }
    chunk=$(echo "$list" | sed -n "${start},$((start + 49))p" | paste -sd, -)
    echo "== $(date -u +%FT%TZ) $lane $fam questions $start-$((start + 49)) of $n left, spent so far \$$spent"
    ./run_eval_anthropic.sh claude-sonnet-5-5 "tomebench/tasks.py@$fam" "tomebench/agent.py@$solver" "logs/tb/$lane" \
      --sample-id "$chunk" --max-samples 4 "$@"
  done
}
bio=$(tr , '\n' < data/tomebench/cite_bio_ids.txt)
reg=$(.venv/bin/python -c "import json; g = json.load(open('data/tomebench/registry_gold_v3.json'))
print('\n'.join(r['id'] for l in open('data/tomebench/registry.jsonl') for r in [json.loads(l)] if r['id'] in g))")
if [ "$1" = fta ]; then
  while pgrep -f "log-dir logs/tb/(so_fta|so_none) " >/dev/null; do sleep 15; done  # a chunk left by an earlier copy
  run so_fta registry "$reg" -S backend=offline_fta
  run so_fta cite "$bio" -S backend=offline_fta
  run so_fta read "$(ids read | head -100)" -S backend=offline_fta
  run so_none read "$(ids read)" -S tools=false
  while pgrep -f "sonnet_tools.sh open" >/dev/null; do sleep 60; done
  run so_fta cite "$(ids cite)" -S backend=offline_fta
  run so_fta read "$(ids read)" -S backend=offline_fta
elif [ "$1" = open ]; then
  while pgrep -f "log-dir logs/tb/(so_open|so_openc) " >/dev/null; do sleep 15; done
  run so_open registry "$reg" -S backend=open
  run so_openc cite "$bio" -S backend=open_cit
  run so_openc read "$(ids read | head -100)" -S backend=open_cit
fi
echo "== done, spent \$$(.venv/bin/python tomebench/claude_spend.py 2>/dev/null)"
