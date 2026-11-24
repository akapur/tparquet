#!/usr/bin/env bash
# Does reading 6 GB of unrelated data before a cold read remove the drive-cache speedup?
# usage: hdd_flush_probe.sh [FMT] [QUERY] [READER...]   (caller wraps in membound)
set -euo pipefail
B=$(dirname "$(readlink -f "$0")")
ROOT=$(readlink -f "$B/../../..")
PY=${PY_STOCK:-$ROOT/target/bench/venv-stock-cp314/bin/python}
TB=${DATA:-$HOME/tmp/tparq-bench/gate}/readset
export DATASET=spinpool/DATA/ubuntu_abebi5/bench DISKS=sda,sdb,sdc,sdd,sde,sdf,sdg CHILD_TIMEOUT_S=900
export OMP_NUM_THREADS=64 POLARS_MAX_THREADS=64
mnt=/bench/hdd/flushprobe
day=2026-10-26
fmt=${1:-Z256k}
query=${2:-cols3}
shift 2 || true
readers=("${@:-pa}")
[[ ${#readers[@]} -gt 0 ]] || readers=(pa)

cleanup() { rm -rf "$mnt"; sudo -n zfs set recordsize=1M "$DATASET"; }
trap cleanup EXIT

sudo -n zfs set recordsize=1M primarycache=metadata "$DATASET"
mkdir -p "$mnt"
dd if=/dev/urandom of="$mnt/flush.bin" bs=8M count=$((${FLUSH_GB:-6} * 128)) status=none
dd if="$TB/$day.$fmt.parquet" of="$mnt/$day.$fmt.parquet" bs=8M status=none
sync
sudo -n zpool sync spinpool

flush() {
    local t0=$SECONDS
    dd if="$mnt/flush.bin" of=/dev/null bs=8M status=none
    echo "  (flush took $((SECONDS - t0)) s)"
}

one() {
    local tag=$1 q=$2 r=$3
    printf '%-24s %-6s %-8s ' "$tag" "$q" "$r"
    "$PY" -u "$B/readbench.py" --one "$mnt/$day.$fmt.parquet" "$q" "$r" 1 "$day" |
        "$PY" -I "$B/probe_fmt.py"
}

echo "=== $fmt $query recordsize=1M $(date +%T)"
for r in "${readers[@]}"; do
    one "after-copy noflush" "$query" "$r"
    one "noflush 2" "$query" "$r"
    one "noflush 3" "$query" "$r"
    for i in 1 2 3; do
        flush
        one "flush $i" "$query" "$r"
    done
    one "noflush after flush 3" "$query" "$r"
done
echo "=== raw"
flush
one "flush" raw os.read
one "noflush" raw os.read
flush
one "flush" raw os.read
echo "DONE rc=0 $(date +%T)"
