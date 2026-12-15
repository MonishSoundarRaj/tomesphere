#!/bin/bash
# One inspect run on the Claude API (key in .env.anthropic, git-ignored), same settings as run_eval.sh plus prompt caching.
# Uses .venv-claude: the same packages as .venv but anthropic<1 (inspect-ai 0.3.258 cannot build requests with anthropic 2.x).
#   ./run_eval_anthropic.sh <claude model> <task> <solver> <log dir> [more inspect args]
cd "$(dirname "$0")"
set -a; . ./.env.anthropic; set +a
export OPENAI_API_KEY=unused   # AstaBench builds a GPT-4o client at import; it is never called
M=$1 T=$2 S=$3 LOG=$4; shift 4
.venv-claude/bin/inspect eval "$T" --solver "$S" --model "anthropic/$M" --cache-prompt true \
  --max-samples 3 --message-limit 90 --token-limit 1000000 --max-tokens 4000 --no-parallel-tool-calls \
  --timeout 300 --retry-on-error 3 --fail-on-error 0.2 --log-dir "$LOG" --display plain "$@" 2>&1 \
  | grep -vE "Warning|warn\(|DEPRECATED|Unexpected exception" | tail -10
