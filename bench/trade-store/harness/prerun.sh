#!/bin/bash
# usage: prerun.sh POOL CAP_GIB  -- Conventions pre-run checks plus the memory pre-step check
B=${B:-$(dirname "$(readlink -f "$0")")}
sudo -n zpool status "$1" | grep -E 'scan:|in progress'
sudo -n zpool iostat "$1" 5 2
"$B/precheck.sh" "$2"
echo "precheck rc=$?"
