#!/usr/bin/env bash
# Why does pa/full read ~2x the file on HDD? One cold read per reader with ARC counter deltas.
# usage: hdd_amp_probe.sh FMT QUERY READER...   (caller wraps in membound)
set -euo pipefail
B=$(dirname "$(readlink -f "$0")")
ROOT=$(readlink -f "$B/../../..")
PY=${PY_STOCK:-$ROOT/target/bench/venv-stock-cp314/bin/python}
TB=${DATA:-$HOME/tmp/tparq-bench/gate}/readset
export DATASET=spinpool/DATA/ubuntu_abebi5/bench DISKS=sda,sdb,sdc,sdd,sde,sdf,sdg CHILD_TIMEOUT_S=900
export OMP_NUM_THREADS=64 POLARS_MAX_THREADS=64
mnt=/bench/hdd/ampprobe
day=2026-10-26
fmt=$1 query=$2
shift 2

cleanup() { rm -rf "$mnt"; sudo -n zfs set recordsize=1M "$DATASET"; }
trap cleanup EXIT

sudo -n zfs set recordsize=1M primarycache=metadata "$DATASET"
mkdir -p "$mnt"
dd if="$TB/$day.$fmt.parquet" of="$mnt/f.parquet" bs=8M status=none
sync
sudo -n zpool sync spinpool

arc() { grep -E '^(demand|prefetch)_data_(hits|iohits|misses)' /proc/spl/kstat/zfs/arcstats | awk '{print $1, $3}'; }

echo "=== $fmt $query size_MB=$(($(stat -c %s "$mnt/f.parquet") / 1000000)) $(date +%T)"
for r in "$@"; do
    arc >"$mnt/arc0"
    out=$("$PY" -u "$B/readbench.py" --one "$mnt/f.parquet" "$query" "$r" 1 "$day" | "$PY" -I "$B/probe_fmt.py")
    arc >"$mnt/arc1"
    echo "$r $out"
    join "$mnt/arc0" "$mnt/arc1" | awk '{printf "    %-22s %10d  (x1M blocks = %.0f MB)\n", $1, $3 - $2, ($3 - $2) * 1.048576}'
done
echo "DONE rc=0 $(date +%T)"
