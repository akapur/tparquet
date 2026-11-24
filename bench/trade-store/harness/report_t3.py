import collections
import json
import sys
from pathlib import Path

B = Path(__file__).resolve().parent
sys.path.insert(0, str(B))
from common import DATA  # noqa: E402

c = collections.Counter()
mx = 0
for line in (DATA / "writes.jsonl").read_text().splitlines():
    d = json.loads(line)
    if d["name"] in ("z9o_delta_all", "z9o_delta_all_256k", "z9o_bss_all", "z9o_bss_all_256k", "zsel", "zsel_256k", "Z", "Z256k", "T256k"):
        c[(d["day"], d["name"])] += 1
        assert d["verified"] is True
        mx = max(mx, d["rss_peak_kib"])
print(len(c), set(c.values()), "max rss GiB", mx / 2**20, "gate 27")
sj = json.loads((B / "shortlist.json").read_text())
for k in ("Z", "Z256k", "T256k"):
    print(k, json.dumps(sj[k]["spec"]))
print(sj["Z"]["zsel_vs_z9o_delta"])
print(sj["Z256k"]["zsel_vs_Z256k_v1"])
print({k: v["passed"] for k, v in sj["Z"]["knobs"].items()}, {k: v["passed"] for k, v in sj["T256k"]["knobs"].items()})
for k in ("Z", "Z256k"):
    print(k)
    for col, v in sj[k]["columns"].items():
        b = v["bytes"]
        print(f"{col:26s}", *[f"{b.get(e, 0) / 1e6:8.2f}" for e in ("dict", "plain", "bss", "delta")], v["choice"])
for line in (DATA / "logs" / "writes.shortlist-v1.jsonl").read_text().splitlines():
    d = json.loads(line)
    if d["day"].startswith("2026"):
        print("v1", d["name"], d["size"], d["write_s"], d["decode"])
