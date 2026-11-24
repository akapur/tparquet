#!/usr/bin/env bash
# Smallest drive-cache flush that works when the flush file is written before the read-set copies
# and read with O_DIRECT. usage: hdd_flush_size_probe.sh [READER]   (caller wraps in membound)
set -euo pipefail
B=$(dirname "$(readlink -f "$0")")
ROOT=$(readlink -f "$B/../../..")
PY=${PY_STOCK:-$ROOT/target/bench/venv-stock-cp314/bin/python}
TB=${DATA:-$HOME/tmp/tparq-bench/gate}/readset
export DATASET=spinpool/DATA/ubuntu_abebi5/bench DISKS=sda,sdb,sdc,sdd,sde,sdf,sdg CHILD_TIMEOUT_S=900
export OMP_NUM_THREADS=64 POLARS_MAX_THREADS=64
mnt=/bench/hdd/flushsize
day=2026-10-26
reader=${1:-pl}
target=$mnt/$day.Z256k.parquet

cleanup() { rm -rf "$mnt"; sudo -n zfs set recordsize=1M "$DATASET"; }
trap cleanup EXIT

sudo -n zfs set recordsize=1M primarycache=metadata "$DATASET"
mkdir -p "$mnt"
dd if=/dev/urandom of="$mnt/flush.bin" bs=8M count=768 status=none
for f in "$TB"/*.parquet; do dd if="$f" of="$mnt/$(basename "$f")" bs=8M status=none; done
sync
sudo -n zpool sync spinpool

flush() {
    local gb=$1 t0
    t0=$EPOCHREALTIME
    dd if="$mnt/flush.bin" of=/dev/null bs=8M count=$((gb * 128)) iflag=direct status=none
    awk -v g="$gb" -v a="$t0" -v b="$EPOCHREALTIME" 'BEGIN{printf "  (flush %s GB took %.1f s)\n", g, b - a}'
}

one() {
    printf '%-18s %-8s ' "$1" "$reader"
    "$PY" -u "$B/readbench.py" --one "$target" cols3 "$reader" 1 "$day" | "$PY" -I "$B/probe_fmt.py"
}

echo "=== Z256k cols3 $reader recordsize=1M $(date +%T)"
one "noflush 1"
one "noflush 2"
for gb in 3 4 6 3 4 6; do
    flush "$gb"
    one "flush ${gb}G"
done
one "noflush 3"
echo "DONE rc=0 $(date +%T)"
