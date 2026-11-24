#!/bin/bash
B=/home/ashwin/Development/ETL/tmp/fmtbench
for i in 1 2 3; do
  sleep 600
  if bash $B/precheck.sh 2; then
    membound 2G /home/ashwin/tmp/fmtbench-venv/bin/python -u $B/summarize.py
    echo "DONE rc=$?"; exit 0
  fi
  echo "precheck attempt $i failed"
done
echo "DONE rc=PRECHECK_FAILED_3"
