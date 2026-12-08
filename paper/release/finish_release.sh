#!/bin/bash
# Runs after the PMC fetch and the NLM fill-in: citation graph, then the final layout of dist/.
# The NLM fill-in starts up to 30 s after the PMC fetch ends, hence the pause between the two waits.
cd "$(dirname "$0")"
PY=../sigir2027/bench/.venv/bin/python
while pgrep -f 'fetch_fulltext.py out/fulltext_want_pmc' >/dev/null; do sleep 60; done
sleep 120
while pgrep -f 'fetch_pmc_xml.py' >/dev/null; do sleep 60; done
echo "fetches done $(date)"
$PY -u build_citations.py dist 2>&1 | tee -a logs/build_citations.txt
[ "${PIPESTATUS[0]}" = 0 ] || { echo "build_citations failed $(date)"; exit 1; }
$PY -u package.py dist 2>&1 | tee -a logs/package.txt
[ "${PIPESTATUS[0]}" = 0 ] || { echo "package failed $(date)"; exit 1; }
$PY -u fix_release.py dist 2>&1 | tee -a logs/fix_release.txt
[ "${PIPESTATUS[0]}" = 0 ] || { echo "fix_release failed $(date)"; exit 1; }
echo "release built $(date)"
