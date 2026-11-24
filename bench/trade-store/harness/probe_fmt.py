import json
import sys

d = json.loads(next(line for line in sys.stdin if line.startswith("{")))
print(f"wall={d['walls'][0]:.3f}s disk_MB={d['disks'][0] / 1e6:.1f}")
