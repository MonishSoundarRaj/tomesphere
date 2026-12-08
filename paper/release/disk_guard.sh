#!/bin/bash
# Pauses (SIGSTOP, nothing killed or deleted) the release jobs if free disk drops below 40 GB, then exits
# so the session is notified. Resume with: pkill -CONT -f 'fetch_fulltext.py|fetch_pmc_xml.py|build_citations.py|package.py'
JOBS='fetch_fulltext.py|fetch_pmc_xml.py|build_citations.py|package.py'
while pgrep -f "finish_release.sh|$JOBS" >/dev/null; do
  free=$(df -g . | awk 'NR==2 {print $4}')
  if [ "$free" -lt 40 ]; then
    pkill -STOP -f "$JOBS"
    echo "PAUSED at $free GB free $(date)"
    exit 1
  fi
  sleep 60
done
echo "release jobs finished, $(df -g . | awk 'NR==2 {print $4}') GB free $(date)"
