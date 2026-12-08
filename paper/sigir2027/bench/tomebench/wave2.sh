#!/bin/bash
# Second wave of benchmark lanes, started by itself: waits until the reading questions are written
# (gen_read.py has exited and data/tomebench/read.jsonl exists) and at most 6 inspect runs are going, then
#   1. the read family for every configuration of wave 1 (4 models offline and without tools, DeepSeek hosted and open)
#   2. DeepSeek tool ablations on all three families: search only; search + get_paper + get_full_text
# Console: logs/console/tb_wave2.txt
cd "$(dirname "$0")/.."
log() { echo "== $(date -u +%FT%TZ) $*" >> logs/console/tb_wave2.txt; }
log "waiting for read.jsonl and free slots"
while pgrep -f gen_read.py > /dev/null || [ ! -s data/tomebench/read.jsonl ] || [ "$(pgrep -f 'inspect eval' | wc -l)" -gt 6 ]; do
  sleep 120
done
log "read lanes start ($(wc -l < data/tomebench/read.jsonl) questions)"
DS=@cf/deepseek-ai/deepseek-v4.1-flash-1017 GO=@cf/openai/gpt-oss-120b GE=@cf/google/gemma-4-26b-a4b-it QW=@cf/qwen/qwen3.8-27b
tomebench/lane.sh ds_off "$DS" read -S backend=offline --max-samples 8 &
tomebench/lane.sh go_off "$GO" read -S backend=offline --max-samples 8 &
tomebench/lane.sh ge_off "$GE" read -S backend=offline --max-samples 8 &
tomebench/lane.sh qw_off "$QW" read -S backend=offline --max-samples 8 &
tomebench/lane.sh ds_hosted "$DS" read -S backend=hosted --max-samples 8 &
tomebench/lane.sh ds_open "$DS" read -S backend=open --max-samples 8 &
(tomebench/lane.sh ds_none "$DS" read -S tools=false --max-samples 10
 tomebench/lane.sh go_none "$GO" read -S tools=false --max-samples 10
 tomebench/lane.sh ge_none "$GE" read -S tools=false --max-samples 10
 tomebench/lane.sh qw_none "$QW" read -S tools=false --max-samples 10) &
wait
log "read lanes done; ablations start"
tomebench/lane.sh ds_abl_search "$DS" registry,cite,read -S backend=offline -S only=search_papers --max-samples 8 &
tomebench/lane.sh ds_abl_sft "$DS" registry,cite,read -S backend=offline -S only=search_papers,get_paper,get_full_text --max-samples 8 &
wait
log "wave 2 done"
