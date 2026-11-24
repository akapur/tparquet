#!/bin/bash
# usage: precheck.sh CAP_GIB   (exit 0 and PRECHECK_OK, or exit 1 and PRECHECK_FAIL)
set -u
if [[ $# -ne 1 || ! $1 =~ ^(0|[1-9][0-9]*)$ ]]; then
    echo "usage: precheck.sh CAP_GIB (whole GiB)" >&2
    exit 2
fi
gib=$((1024 * 1024 * 1024))
cap_bytes=$(($1 * gib))
limit_bytes=$((190 * gib))
cur=$(systemctl show user-1000.slice -p MemoryCurrent --value) || {
    echo "PRECHECK_FAIL: systemctl show user-1000.slice failed (rc=$?)"
    exit 1
}
if [[ ! $cur =~ ^[0-9]+$ ]]; then
    echo "PRECHECK_FAIL: MemoryCurrent unreadable: [$cur]"
    exit 1
fi
echo "current_bytes=$cur cap_bytes=$cap_bytes sum_bytes=$((cur + cap_bytes)) limit_bytes=$limit_bytes"
if ((cur + cap_bytes <= limit_bytes)); then
    echo PRECHECK_OK
    exit 0
fi
echo PRECHECK_FAIL
exit 1
