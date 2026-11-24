import os
import sys
import time

path, disks = sys.argv[1], set(sys.argv[2].split(","))


def disk_bytes():
    with open("/proc/diskstats") as f:
        return sum(int(p[5]) * 512 for p in (line.split() for line in f) if p[2] in disks)


def arc(key):
    with open("/proc/spl/kstat/zfs/arcstats") as f:
        return next(int(p[2]) for p in (line.split() for line in f) if p and p[0] == key)


for rep in range(2):
    b0, h0, m0, t0 = disk_bytes(), arc("hits"), arc("misses"), time.perf_counter()
    fd = os.open(path, os.O_RDONLY)
    os.posix_fadvise(fd, 0, 0, os.POSIX_FADV_DONTNEED)
    while os.read(fd, 8 << 20):
        pass
    os.close(fd)
    t1 = time.perf_counter()
    print(
        f"rep {rep}: size_MB={os.path.getsize(path) / 1e6:.1f} disk_MB={(disk_bytes() - b0) / 1e6:.1f} "
        f"wall={t1 - t0:.2f}s arc_hits={arc('hits') - h0} arc_misses={arc('misses') - m0}"
    )
