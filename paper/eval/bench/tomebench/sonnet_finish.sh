#!/bin/bash
# Claude Sonnet 5.5, finishing its runs (2026-12-13): all 300 reading questions with paging (get_full_text takes an
# offset), as tomebench/read_rerun.sh did for the Workers AI models (its first 100 from before paging are in
# logs/tb_read16k), then the 50 arXiv cite questions it had not answered. Chunks of 50 as in sonnet_tools.sh, two
# passes so questions that ended in an error run again; stops once the Claude key's spend (tomebench/claude_spend.py)
# reaches LIMIT, $55 over the spend at the start (the user allowed $50-60 on the new key).
# Europe PMC with paging is on :7927; the servers on :7906 and :7917 were started before the offset was added.
#   tomebench/sonnet_finish.sh fta    # our tools with full-text search (:7913): read, then arXiv cite (logs/tb/so_fta)
#   tomebench/sonnet_finish.sh open   # Europe PMC + OpenAlex with citation tools (:7927): read (logs/tb/so_openc)
cd "$(dirname "$0")/.."
export OPEN_CIT_TOOLS=${OPEN_CIT_TOOLS:-http://127.0.0.1:7927}
LIMIT=${LIMIT:?set LIMIT to the spend at which to stop}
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
  local lane=$1 fam=$2 all=$3 list n solver spent chunk pass
  shift 3
  solver=find_all; [ "$fam" = read ] && solver=read_qa
  for pass in 1 2; do
    list=$(todo "$lane" "$fam" "$all")
    [ -z "$list" ] && return
    n=$(echo "$list" | wc -l)
    for start in $(seq 1 50 "$n"); do
      spent=$(.venv/bin/python tomebench/claude_spend.py "$LIMIT" 2>/dev/null) || { echo "== stop: Claude spend \$$spent reached \$$LIMIT"; exit 0; }
      chunk=$(echo "$list" | sed -n "${start},$((start + 49))p" | paste -sd, -)
      echo "== $(date -u +%FT%TZ) $lane $fam pass $pass questions $start-$((start + 49)) of $n left, spent so far \$$spent"
      ./run_eval_anthropic.sh claude-sonnet-5-5 "tomebench/tasks.py@$fam" "tomebench/agent.py@$solver" "logs/tb/$lane" \
        --sample-id "$chunk" --max-samples 4 "$@"
    done
  done
}
if [ "$1" = fta ]; then
  run so_fta read "$(ids read)" -S backend=offline_fta
  bio=$(tr , '\n' < data/tomebench/cite_bio_ids.txt)
  run so_fta cite "$(ids cite | grep -vxF "$bio")" -S backend=offline_fta
elif [ "$1" = open ]; then
  run so_openc read "$(ids read)" -S backend=open_cit
fi
echo "== $(date -u +%FT%TZ) $1 done, spent \$$(.venv/bin/python tomebench/claude_spend.py 2>/dev/null)"
