#!/bin/bash
# DeepSeek re-runs after Tomesphere stopped serving arXiv full text and figures (2026-11-18, PR #42):
# the CS benchmarks, where agents opened arXiv full text in 11-82% of questions. Tool server :7904
# from services2.sh on 49b36ec. Logs: logs/<task>_noarxivft.
cd "$(dirname "$0")"
D=@cf/deepseek-ai/deepseek-v4.1-flash-1017
export TOME_TOOLS=http://127.0.0.1:7904
# Refuse to start unless the tool server withholds arXiv full text.
curl -s -X POST $TOME_TOOLS/call -H content-type:application/json -d '{"name":"get_full_text","arguments":{"id":"1706.03762"}}' \
  | grep -q "does not host the full text" || { echo "tool server still serves arXiv full text; not started"; exit 1; }
SUFFIX=_noarxivft ./run_set.sh $D true pf > logs/console/noarxivft_pf.txt 2>&1 &
SUFFIX=_noarxivft ./run_set.sh $D true cite > logs/console/noarxivft_cite.txt 2>&1 &
SUFFIX=_noarxivft ./run_set.sh $D true pasa auto > logs/console/noarxivft_pasa.txt 2>&1 &
wait
echo NOARXIVFT_DONE
