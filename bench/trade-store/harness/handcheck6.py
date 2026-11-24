import json
import statistics as st
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import DATA  # noqa: E402

rows = {}
for line in open(DATA / "results.jsonl"):
    r = json.loads(line)
    rows[(r["label"], r["fmt"], r["query"], r["reader"], r["round"])] = r


def walls(lab, f, q, rd):
    return [rows[(lab, f, q, rd, k)]["wall"] for k in range(3)]


print("cell hdd-1M Z full pa", st.median(walls("hdd-1M", "Z", "full", "pa")))


def bk(lab, f, q, k):
    return min(r["wall"] for (l, ff, qq, rd, kk), r in rows.items() if l == lab and ff == f and qq == q and kk == k)


print(
    "within hdd-1M Z256k cols3 round 1",
    bk("hdd-1M", "Z256k", "cols3", 1) / min(bk("hdd-1M", g, "cols3", 1) for g in ["base", "Z", "Z256k", "T256k"]),
)
a = [rows[("hdd-256K", "base", "full", "pa", k)] for k in range(3)]
print("amp hdd-256K base full pa", st.median(r["disk"] / r["needed"] for r in a))


def best(lab, f, q):
    rds = {rd for (l, ff, qq, rd, kk) in rows if l == lab and ff == f and qq == q}
    return min(st.median(walls(lab, f, q, rd)) for rd in rds)


for f in ["base", "Z", "Z256k", "T256k"]:
    b = {rs: (best(f"hdd-{rs}", f, "full"), best(f"hdd-{rs}", f, "tickers10")) for rs in ["1M", "256K"]}
    mf = min(v[0] for v in b.values())
    mt = min(v[1] for v in b.values())
    q = [rs for rs, v in b.items() if v[0] <= 1.1 * mf and v[1] <= 1.1 * mt]
    print("rs*", f, b, q)
