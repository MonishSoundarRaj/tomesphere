#!/bin/bash
# Tool servers for the final runs: origin/main's MCP tool code (/tmp/tomesphere-bench2) with the
# internal token, so benchmark traffic isn't rate-limited per IP, one per search pipeline:
#   :7904 live search (BM25 + bge-m3 re-scoring), :7905 search_mode=legacy, :7906 search_mode=bm25
# Needs the Cloudflare relay (:7901) from services.sh.
cd "$(dirname "$0")"
B=$PWD
cp toolserver.ts /tmp/tomesphere-bench2/.bench-toolserver.ts
cd /tmp/tomesphere-bench2
TOOLSERVER_PORT=7904 npx tsx --env-file="$B/.env.bench2" .bench-toolserver.ts &
TOOLSERVER_PORT=7905 TOME_SEARCH_MODE=legacy npx tsx --env-file="$B/.env.bench2" .bench-toolserver.ts &
TOOLSERVER_PORT=7906 TOME_SEARCH_MODE=bm25 npx tsx --env-file="$B/.env.bench2" .bench-toolserver.ts &
wait
