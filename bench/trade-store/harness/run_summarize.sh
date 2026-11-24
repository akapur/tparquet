#!/bin/bash
B=${B:-$(dirname "$(readlink -f "$0")")}
ROOT=$(readlink -f "$B/../../..")
PY=${PY_STOCK:-$ROOT/target/bench/venv-stock-cp314/bin/python}
for i in 1 2 3; do
  sleep 600
  if bash $B/precheck.sh 2; then
    membound 2G "$PY" -u $B/summarize.py
    echo "DONE rc=$?"; exit 0
  fi
  echo "precheck attempt $i failed"
done
echo "DONE rc=PRECHECK_FAILED_3"
