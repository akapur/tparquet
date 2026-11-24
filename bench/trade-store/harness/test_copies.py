import io, json, os, subprocess, sys, tempfile
from contextlib import redirect_stdout
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_results
import readbench as rb

G = rb.GAP_MIN
BLK = rb.FILLER_BLOCK
assert G == 6_442_450_944 and BLK == 8 << 20
real_dd_filler, real_disk_bytes = rb.dd_filler, rb.disk_bytes

copies = {"2026-10-26": 2, "2018-06-13": 3}
order = rb.write_order(copies)
# write order: every format of the first copy of each day, then the later copies (counts in formats)
n = len(rb.FMTS_ALL)
assert order[:2 * n] == [("2026-10-26", f, 0) for f in rb.FMTS_ALL] + [("2018-06-13", f, 0) for f in rb.FMTS_ALL]
assert order[4 * n:] == [("2018-06-13", f, 2) for f in rb.FMTS_ALL] and len(order) == 5 * n
assert rb.parse_copies("2026-10-26:4,2018-06-13:10") == {"2026-10-26": 4, "2018-06-13": 10}

sizes = {c: 10 + i for i, c in enumerate(order)}
gaps = rb.initial_gaps(order, sizes, 1000)
assert gaps[order[-1]] == 1000 and gaps[order[-2]] == 1000 + sizes[order[-1]], "filler.bin is written last"
assert gaps[order[0]] == 1000 + sum(sizes.values()) - sizes[order[0]]
print("write order and initial gaps OK")

copies = {"d": 2}
gaps = {("d", "A", 0): G, ("d", "A", 1): G - 1, ("d", "B", 0): 5, ("d", "B", 1): G + 9}
assert rb.rested_copy(gaps, copies, "d", "B") == 1
assert rb.rested_copy({**gaps, ("d", "B", 0): G + 9}, copies, "d", "B") == 0, "ties go to the lower copy"
remaining = [{"day": "d", "fmt": "B"}, {"day": "d", "fmt": "A"}]
assert rb.first_rested(remaining, gaps, copies) == 0
low = {k: G - 1 for k in gaps}
low[("d", "A", 1)] = G
assert rb.first_rested(remaining, low, copies) == 1, "skips a format with no rested copy"
assert rb.first_rested(remaining, {k: 0 for k in gaps}, copies) is None, "none rested"
rb.record_read(gaps, ("d", "B", 1), 100)
assert gaps == {("d", "A", 0): G + 100, ("d", "A", 1): G + 99, ("d", "B", 0): 105, ("d", "B", 1): 0}
print("scheduling OK")

tmp = Path(tempfile.mkdtemp())
with open(tmp / "filler.bin", "wb") as f:
    f.truncate(5 * BLK + 100)
dd_calls = []


def fake_dd(path: Path, skip: int, count: int, disks: set[str]) -> int:
    dd_calls.append((path.name, skip, count, disks))
    return count * BLK + 1


rb.dd_filler = fake_dd
filler = rb.Filler(tmp / "filler.bin", {"sda"})
assert filler.blocks == 5 and filler.cursor == 0
rb.GAP_MIN = 5 * BLK
gaps = {("d", "A", 0): 0, ("d", "A", 1): 2 * BLK + 5, ("d", "B", 0): 7, ("d", "B", 1): 0}
assert rb.pick_next(remaining, dict.fromkeys(gaps, 5 * BLK), copies, filler) == (0, 0) and not dd_calls, "rested: no filler"
filler.cursor = 3
before = dict(gaps)
assert rb.pick_next(remaining, gaps, copies, filler) == (1, 3 * BLK + 2)
assert dd_calls == [("filler.bin", 3, 2, {"sda"}), ("filler.bin", 0, 1, {"sda"})], "stops at the end, wraps, rounds up to 8 MiB"
assert filler.cursor == 1
assert gaps == {k: v + 3 * BLK + 2 for k, v in before.items()}, "filler disk bytes reach every gap"
assert rb.rested_copy(gaps, copies, "d", "A") == 1 and gaps[("d", "A", 1)] >= rb.GAP_MIN
dd_calls.clear()
assert filler.read(BLK + 1) == 2 * BLK + 1 and dd_calls == [("filler.bin", 1, 2, {"sda"})], "rounds up to 8 MiB"
rb.dd_filler = lambda path, skip, count, disks: 0
try:
    rb.pick_next(remaining, dict.fromkeys(gaps, 0), copies, filler)
    raise AssertionError("a filler read that moves no disk bytes must stop the run")
except RuntimeError as e:
    assert "moved 0 disk bytes" in str(e), e
rb.GAP_MIN = G
rb.dd_filler = real_dd_filler
counter = iter([100, 100 + 2 * BLK])
rb.disk_bytes = lambda disks: next(counter)
assert rb.dd_filler(tmp / "filler.bin", 3, 2, {"sda"}) == 2 * BLK
rb.disk_bytes = lambda disks: 0
(tmp / "bin").mkdir()
(tmp / "bin" / "dd").write_text(f'#!/bin/bash\necho "$*" > {tmp}/dd_args.txt\n')
(tmp / "bin" / "dd").chmod(0o755)
path_before = os.environ["PATH"]
os.environ["PATH"] = f"{tmp / 'bin'}:{path_before}"
rb.dd_filler(tmp / "filler.bin", 3, 2, {"sda"})
os.environ["PATH"] = path_before
dd_args = (tmp / "dd_args.txt").read_text().split()
assert dd_args == [f"if={tmp / 'filler.bin'}", "iflag=direct", "bs=8M", "skip=3", "count=2", "of=/dev/null", "status=none"], dd_args
try:
    rb.dd_filler(tmp / "missing.bin", 0, 1, {"sda"})
    raise AssertionError("a failed filler dd must stop the run")
except subprocess.CalledProcessError:
    pass
rb.disk_bytes = real_disk_bytes
print("filler OK")


def row(fmt: str, reader: str, rnd: int, order: int, gap: int, **kw) -> dict:
    base = {"label": "nvme-1M-x", "storage": "nvme", "rs": "1M", "day": "2018-06-13", "fmt": fmt, "query": "cols3",
            "reader": reader, "round": rnd, "order": order, "copy": 0, "gap_bytes": gap, "filler_bytes": 0, "wall": 1.0,
            "cpu": 1.0, "disk": 100, "settle_timeout": False, "rss_base_kib": 1, "rss_peak_kib": 2, "result": 5,
            "needed": 100, "size": 200, "alloc": 200, "timeout": False, "error": None}
    return {**base, **kw}


def check(rows: list[dict]) -> tuple[int, str]:
    d = Path(tempfile.mkdtemp())
    (d / "results.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    check_results.DATA = d
    buf = io.StringIO()
    with redirect_stdout(buf):
        rc = check_results.main(["--partial", "nvme-1M-x"])
    return rc, buf.getvalue()


good = [row("Z", "pa", 0, 0, G), row("Z", "pl", 0, 1, G + 5, filler_bytes=BLK), row("Z", "pl", 1, 0, 2 * G),
        row("Z", "pa", 1, 1, G, filler_bytes=3)]
rc, out = check(good)
assert rc == 0 and "OK 4 rows" in out and f"gap_bytes min {G:,} median {G + 2:,.0f}" in out, out
assert f"filler_bytes > 0 on 2 rows, sum {BLK + 3:,}" in out, out
rc, out = check(good[:3] + [row("Z", "pa", 1, 1, G - 1)])
assert rc == 1 and "gap: nvme-1M-x 2018-06-13 Z cols3 pa 1: gap_bytes 6442450943 < GAP_MIN" in out, out
for field in ("gap_bytes", "filler_bytes"):
    old = {k: v for k, v in row("Z", "pa", 0, 0, G).items() if k != field}
    rc, out = check(good[1:] + [old])
    assert rc == 1 and "old layout" in out, (field, out)
print("check_results gap gate and filler summary OK")
