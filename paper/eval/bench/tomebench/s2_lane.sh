#!/bin/bash
# DeepSeek on the Semantic Scholar tools (s2_toolserver.py :7918), started once the search-alone run
# (tomebench/s2_retrieval.py) has let go of the key, since both share its 1 request a second (2026-11-27).
# The three families run side by side: the key's rate, not the model, then sets the pace (about 2 questions a minute).
cd "$(dirname "$0")/.."
while pgrep -f 'tomebench/s2_retrieval.py' > /dev/null; do sleep 60; done
echo "== $(date -u +%FT%TZ) s2_retrieval done; starting ds_s2" >> logs/console/tb_ds_s2.txt
for F in registry cite read; do
  tomebench/lane.sh ds_s2 @cf/deepseek-ai/deepseek-v4.1-flash-1017 $F -S backend=s2 --max-samples 5 &
done
wait
