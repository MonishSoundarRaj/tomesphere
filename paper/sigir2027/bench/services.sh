#!/bin/bash
# Background services for benchmark runs, all local and free: the Cloudflare token relay
# (:7901) and the tool server (:7900) running origin/main's MCP tool code from
# /tmp/tomesphere-bench. The tools call the live tomesphere.com API, as the MCP server does.
# Setup once: git worktree add /tmp/tomesphere-bench origin/main && (cd /tmp/tomesphere-bench && npm ci)
cd "$(dirname "$0")"
B=$PWD
python3 -I cf_proxy.py &
cp toolserver.ts /tmp/tomesphere-bench/.bench-toolserver.ts
(cd /tmp/tomesphere-bench && npx tsx --env-file="$B/.env.bench" .bench-toolserver.ts) &
wait
