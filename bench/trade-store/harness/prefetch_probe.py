import os
import sys
import time

path, disks = sys.argv[1], set(sys.argv[2].split(","))
size = os.path.getsize(path)


def disk_bytes():
    with open("/proc/diskstats") as f:
        return sum(int(p[5]) * 512 for p in (line.split() for line in f) if p[2] in disks)


def partial_read(fraction):
    fd = os.open(path, os.O_RDONLY)
    remaining = int(size * fraction)
    while remaining > 0:
        remaining -= len(os.read(fd, min(8 << 20, remaining)))
    os.close(fd)


def full_read():
    fd = os.open(path, os.O_RDONLY)
    while os.read(fd, 8 << 20):
        pass
    os.close(fd)


def measured(label, fn):
    b0 = disk_bytes()
    fn()
    print(f"{label:<40} disk/size={(disk_bytes() - b0) / size:.3f}", flush=True)


for pause in (0, 2, 10, 30):
    measured(f"partial 50% (then pause {pause}s)", lambda: partial_read(0.5))
    time.sleep(pause)
    measured(f"  full read after {pause}s pause", full_read)
    time.sleep(30)
