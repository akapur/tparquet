#!/usr/bin/env bash
# Is the first read after a copy faster (drive cache)? Copy, then 4 remount+read cycles;
# then read 8 GB of other data and read the file again.
set -euo pipefail
dataset=spinpool/DATA/ubuntu_abebi5/bench
mnt=/bench/hdd/cacheprobe
disks=sda,sdb,sdc,sdd,sde,sdf,sdg
B=$(dirname "$(readlink -f "$0")")
TB=${DATA:-$HOME/tmp/tparq-bench/gate}/readset
rs=${1:-256K}

cleanup() { rm -rf "$mnt"; sudo -n zfs set recordsize=1M "$dataset"; }
trap cleanup EXIT

sudo -n zfs set recordsize="$rs" "$dataset"
mkdir -p "$mnt"
dd if="$TB/2026-10-26.Z.parquet" of="$mnt/probe.bin" bs=8M status=none
sync; sudo -n zpool sync spinpool

timed_read() {
  sudo -n zfs unmount "$dataset"; sudo -n zfs mount "$dataset"; sleep 3
  printf '%-28s ' "$1"
  python3 -I "$B/read_probe.py" "$2" "$disks" | head -n 1
}

for i in 1 2 3 4; do timed_read "probe read $i" "$mnt/probe.bin"; done
for f in base T256k Z256k; do dd if="$TB/2026-10-26.$f.parquet" of="$mnt/filler.$f" bs=8M status=none; done
sync; sudo -n zpool sync spinpool
for f in base T256k Z256k; do timed_read "filler $f (just written)" "$mnt/filler.$f"; done
timed_read "probe after 4.5 GB filler" "$mnt/probe.bin"
timed_read "probe again" "$mnt/probe.bin"
