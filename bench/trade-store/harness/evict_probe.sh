#!/usr/bin/env bash
# mmap-read a file, then try evictions and measure page cache and a read()'s disk bytes.
set -euo pipefail
dataset=rpool/bench
f=/bench/nvme/evprobe.bin
B=$(dirname "$(readlink -f "$0")")
res() { fincore -nb -o RES "$f"; }
dd if="${DATA:-$HOME/tmp/tparq-bench/gate}/readset/2018-06-13.base.parquet" of="$f" bs=8M status=none
sync; sudo -n zpool sync rpool; sleep 3

python3 -I "$B/mmap_probe.py" "$f" nvme0n1,nvme1n1 --mmap
echo "after mmap:            cached=$(res)"
python3 -I -c "import os,sys; fd=os.open(sys.argv[1],os.O_RDONLY); os.posix_fadvise(fd,0,0,os.POSIX_FADV_DONTNEED); os.close(fd)" "$f"
echo "after fadvise:         cached=$(res)"
sudo -n zfs unmount "$dataset"; sudo -n zfs mount "$dataset"
echo "after remount:         cached=$(res)"
echo "read() disk/size after remount: $(python3 -I "$B/mmap_probe.py" "$f" nvme0n1,nvme1n1 --read)"
rm -f "$f"
