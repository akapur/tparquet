#!/usr/bin/env bash
# Usage: cold_probe.sh SRC_FILE DATASET POOL DISKS(comma)
set -euo pipefail
src=$1 dataset=$2 pool=$3 disks=$4
mount=$(zfs get -H -o value mountpoint "$dataset")
dst=$mount/coldprobe.bin

disk_bytes() {
  awk -v d=",$disks," 'index(d, "," $3 ",") { s += $6 } END { printf "%d", s * 512 }' /proc/diskstats
}
arc() { awk -v k="$1" '$1 == k { print $3 }' /proc/spl/kstat/zfs/arcstats; }

read_once() {
  local label=$1 b0 b1 h0 h1 m0 m1 t0 t1
  b0=$(disk_bytes); h0=$(arc hits); m0=$(arc misses); t0=$(date +%s.%N)
  python3 -c "
import os, sys
fd = os.open(sys.argv[1], os.O_RDONLY)
os.posix_fadvise(fd, 0, 0, os.POSIX_FADV_DONTNEED)
while os.read(fd, 8 << 20): pass
os.close(fd)" "$dst"
  t1=$(date +%s.%N); b1=$(disk_bytes); h1=$(arc hits); m1=$(arc misses)
  printf '%-22s disk_MB=%8.1f wall=%6.2fs arc_hits=%d arc_misses=%d\n' \
    "$label" "$(awk -v a=$b0 -v b=$b1 "BEGIN{print (b-a)/1e6}")" "$(awk -v a=$t0 -v b=$t1 "BEGIN{print b-a}")" $((h1 - h0)) $((m1 - m0))
}

echo "file: $(stat -c %s "$src") bytes; primarycache=$(zfs get -H -o value primarycache "$dataset")"
cp "$src" "$dst"
sync
sudo -n zpool sync "$pool"
read_once "after cp+sync"
read_once "second read"
sudo -n zfs unmount "$dataset"
sudo -n zfs mount "$dataset"
read_once "after remount"
read_once "after remount, 2nd"
rm -f "$dst"
