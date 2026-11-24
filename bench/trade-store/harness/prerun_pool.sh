#!/bin/bash
# usage: prerun_pool.sh POOL CAP_GIB  -- Conventions pre-run checks for a read sweep, then precheck.sh.
set -u
pool=$1
cap=$2
B=/home/ashwin/Development/ETL/tmp/fmtbench
sudo -n zpool status "$pool" | grep -E 'state:|scan:|in progress'
if sudo -n zpool status "$pool" | grep -qE 'scrub in progress|resilver in progress'; then
    echo "PRERUN_FAIL: scrub or resilver in progress on $pool"
    exit 1
fi
sudo -n zpool iostat "$pool" 5 2
"$B/precheck.sh" "$cap"
