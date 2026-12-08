#!/bin/bash
# Final benchmark runs on the live search (BM25 + bge-m3 re-scoring, tool server :7904), after
# deploy_dense.sh. Three lanes so the app server isn't overloaded; logs/<task>_final etc.
cd "$(dirname "$0")"
# Refuse to start unless dense re-scoring answers on the app server (else search silently falls back).
ssh -i ~/.ssh/tomesphere-ec2.pem ec2-user@YOUR_SERVER "curl -s -m 20 -X POST http://127.0.0.1:7810/dense -H content-type:application/json -d '{\"q\":\"attention\",\"ids\":[\"1706.03762\"]}'" \
  | grep -q '"ids"' || { echo "dense re-scoring not answering; final runs not started"; exit 1; }
D=@cf/deepseek-ai/deepseek-v4.1-flash-1017
export TOME_TOOLS=http://127.0.0.1:7904
# Workers AI retires Nemotron 3 and Kimi K2.6 (the PaperFindingBench grader) on 2026-11-20, so
# PaperFindingBench and Nemotron go first in their lanes.
# Lane 1: DeepSeek, all six benchmarks.
SUFFIX=_final ./run_set.sh $D true pf lfs qa cite pasa auto > logs/console/final_deepseek.txt 2>&1 &
# Lane 2: gpt-oss and Gemma, then gpt-oss tool ablations.
{ for m in @cf/openai/gpt-oss-120b @cf/google/gemma-4-26b-a4b-it; do
    SUFFIX=_final ./run_set.sh $m true lfs qa cite pasa; done
  ONLY=search_papers SUFFIX=_final_abl ./run_set.sh @cf/openai/gpt-oss-120b true lfs qa
  ONLY=search_papers,get_paper,get_full_text SUFFIX=_final_abl ./run_set.sh @cf/openai/gpt-oss-120b true lfs qa
} > logs/console/final_other_models.txt 2>&1 &
# Lane 3: Nemotron, then DeepSeek repeats for error bars.
{ SUFFIX=_final ./run_set.sh @cf/nvidia/nemotron-3-120b-a12b true lfs qa cite pasa
  SUFFIX=_final_rep2 ./run_set.sh $D true lfs qa; SUFFIX=_final_rep3 ./run_set.sh $D true lfs qa; } > logs/console/final_repeats.txt 2>&1 &
wait
echo FINAL_RUNS_DONE
