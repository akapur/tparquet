"""mmap-read a file in a child, then measure a fadvise+read() in a fresh child after a pause."""

import mmap
import os
import subprocess
import sys
import time

path, disks = sys.argv[1], set(sys.argv[2].split(","))
size = os.path.getsize(path)


def disk_bytes():
    with open("/proc/diskstats") as f:
        return sum(int(p[5]) * 512 for p in (line.split() for line in f) if p[2] in disks)


def cached_pages():
    out = subprocess.run(["fincore", "-nb", "-o", "RES", path], capture_output=True, text=True).stdout.split()
    return int(out[0]) if out else -1


if sys.argv[3:] == ["--mmap"]:
    with open(path, "rb") as f, mmap.mmap(f.fileno(), 0, prot=mmap.PROT_READ) as m:
        total = sum(m[i] for i in range(0, size, 4096))
    sys.exit(0)
if sys.argv[3:] == ["--read"]:
    fd = os.open(path, os.O_RDONLY)
    os.posix_fadvise(fd, 0, 0, os.POSIX_FADV_DONTNEED)
    b0 = disk_bytes()
    while os.read(fd, 8 << 20):
        pass
    os.close(fd)
    print(f"{(disk_bytes() - b0) / size:.3f}")
    sys.exit(0)

for pause in (3, 8, 15):
    subprocess.run([sys.executable, "-I", __file__, path, sys.argv[2], "--mmap"], check=True)
    after_mmap = cached_pages()
    time.sleep(pause)
    ratio = subprocess.run(
        [sys.executable, "-I", __file__, path, sys.argv[2], "--read"], capture_output=True, text=True, check=True
    ).stdout.strip()
    print(f"pause {pause:>2}s: page-cache bytes after mmap={after_mmap}, then read() disk/size={ratio}", flush=True)
    time.sleep(20)
