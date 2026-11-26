"""gate.py LABEL  -- the gate (D8) and the diagnosis (D9) of docs/plans/2026-11-22-P2-trade-store-gate.md from the
rows of LABEL in DATA/results.jsonl; prints the report and writes it to DATA/gate-<LABEL>.md.

M(fmt, query, reader) is the median wall over rounds of the latest row of each (day, fmt, query, reader, round);
rows with an error, a timeout or no wall do not count. Per day (2026-10-26 gates; any other day is reported):
  G1  M(T256k, full, pa)      / M(Z256k, full, pa)       <= 1.10
  G2  M(T256k, cols3, pa)     / M(Z256k, cols3, pa)      <= 1.10
  G3  M(T256k, tickers10, pa) / M(Z256k, tickers10, pa)  <= 1.00
  G4  M(TS256k, full, pa)     / M(T256k, full, pa)       <= 1.10
  G5  |M(T256k, q, pa) - M(T256k, q, cpp)| / M(T256k, q, cpp) <= 0.10, for q of full, cols3, ticker1, tickers10
each as one line `G<n> DAY <what> ratio <r> limit <l> PASS|FAIL` (MISSING when a figure is absent), then
`GATE DAY G1-G5 PASS|FAIL`. G6 (Task 4's correctness) and G7 (Task 3's parity) come from those tasks' logs.
The D9 table: per (day, fmt, query, reader), the number of rounds, the median wall and CPU (s), disk bytes
(/proc/diskstats) and process read_bytes (MB = 1e6 bytes), the needed bytes (the compressed column chunks the query
needs, from the footer), the read amplification = median disk / needed, and for full and cols3 the decode-only
time M(dec) (pa_dec for the pa readers, cpp_dec for the cpp readers) and the I/O share = 1 - M(dec) / M(reader).
The exit code is 0 whatever the verdict (1 on a LABEL with no rows): the verdict is in the report."""

import json
import statistics
import sys
from collections import defaultdict
from pathlib import Path

B = Path(__file__).resolve().parent
sys.path.insert(0, str(B))

GATE_DAY = "2026-10-26"
KEY_FIELDS = ("day", "fmt", "query", "reader", "round")
RATIOS = [  # (gate, (fmt, query, reader) numerator, denominator, limit)
    ("G1", ("T256k", "full", "pa"), ("Z256k", "full", "pa"), 1.10),
    ("G2", ("T256k", "cols3", "pa"), ("Z256k", "cols3", "pa"), 1.10),
    ("G3", ("T256k", "tickers10", "pa"), ("Z256k", "tickers10", "pa"), 1.00),
    ("G4", ("TS256k", "full", "pa"), ("T256k", "full", "pa"), 1.10),
]
G5_QUERIES = ["full", "cols3", "ticker1", "tickers10"]
G5_LIMIT = 0.10
EPS = 1e-9  # a ratio equal to its limit passes, whatever the float rounding of the division
MB = 1e6
FMT_ORDER = ["Z256k", "T256k", "TS256k"]
QUERY_ORDER = ["raw", "full", "cols3", "ticker1", "tickers10"]
READER_ORDER = ["os.read", "pa", "pa_nopb", "pa_coal", "pa_mem", "pa_dec", "cpp", "cpp_nopb", "cpp_coal", "cpp_dec"]


def load(data: Path, label: str) -> list[dict]:
    latest = {}
    for line in (data / "results.jsonl").read_text().splitlines():
        if not line.strip():
            continue
        r = json.loads(line)
        if r.get("label") == label:
            latest[tuple(r[k] for k in KEY_FIELDS)] = r
    return [r for r in latest.values() if r.get("error") is None and not r.get("timeout") and r.get("wall") is not None]


def medians(rows: list[dict]) -> dict:
    """(day, fmt, query, reader) -> {n, wall, cpu, disk, read_bytes, needed}; a field no row has is None."""
    groups = defaultdict(list)
    for r in rows:
        groups[(r["day"], r["fmt"], r["query"], r["reader"])].append(r)
    out = {}
    for k, rs in groups.items():
        m = {"n": len(rs)}
        for f in ("wall", "cpu", "disk", "read_bytes", "needed"):
            vals = [r[f] for r in rs if r.get(f) is not None]
            m[f] = statistics.median(vals) if vals else None
        out[k] = m
    return out


def wall(med: dict, day: str, fqr: tuple[str, str, str]) -> float | None:
    m = med.get((day, *fqr))
    return None if m is None else m["wall"]


def verdict(ratio: float | None, limit: float) -> str:
    if ratio is None:
        return "MISSING"
    return "PASS" if ratio <= limit + EPS else "FAIL"


def fmt_ratio(ratio: float | None) -> str:
    return "n/a" if ratio is None else f"{ratio:.3f}"


def gate_lines(med: dict, day: str) -> list[str]:
    lines, verdicts = [], []
    for g, num, den, limit in RATIOS:
        a, b = wall(med, day, num), wall(med, day, den)
        ratio = None if a is None or b is None or b == 0 else a / b
        v = verdict(ratio, limit)
        verdicts.append(v)
        lines.append(f"{g} {day} M({','.join(num)}) / M({','.join(den)}) ratio {fmt_ratio(ratio)} limit {limit:.2f} {v}")
    for q in G5_QUERIES:
        pa_, cpp = wall(med, day, ("T256k", q, "pa")), wall(med, day, ("T256k", q, "cpp"))
        ratio = None if pa_ is None or cpp is None or cpp == 0 else abs(pa_ - cpp) / cpp
        v = verdict(ratio, G5_LIMIT)
        verdicts.append(v)
        lines.append(f"G5 {day} T256k {q} |M(pa) - M(cpp)| / M(cpp) ratio {fmt_ratio(ratio)} limit {G5_LIMIT:.2f} {v}")
    overall = "PASS" if all(v == "PASS" for v in verdicts) else "FAIL"
    lines.append(f"GATE {day}{'' if day == GATE_DAY else ' (reported, not gating)'} G1-G5 {overall}")
    return lines


def num(x: float | None, scale: float = 1.0, digits: int = 3) -> str:
    return "n/a" if x is None else f"{x / scale:.{digits}f}"


def order_key(k: tuple[str, str, str, str]) -> tuple:
    def idx(seq, v):
        return (seq.index(v), v) if v in seq else (len(seq), v)

    return (k[0] != GATE_DAY, k[0], idx(FMT_ORDER, k[1]), idx(QUERY_ORDER, k[2]), idx(READER_ORDER, k[3]))


def d9_lines(med: dict) -> list[str]:
    lines = [
        "| day | fmt | query | reader | n | wall s | cpu s | disk MB | read MB | needed MB | amp | dec s | io share |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for k in sorted(med, key=order_key):
        day, fmt, query, reader = k
        m = med[k]
        amp = None if m["disk"] is None or not m["needed"] else m["disk"] / m["needed"]
        dec = share = ""
        if query in ("full", "cols3") and reader != "os.read":
            d = wall(med, day, (fmt, query, "cpp_dec" if reader.startswith("cpp") else "pa_dec"))
            dec = num(d)
            share = num(None if d is None or not m["wall"] else 1 - d / m["wall"])
        cells = [day, fmt, query, reader, str(m["n"]), num(m["wall"]), num(m["cpu"]), num(m["disk"], MB, 1),
                 num(m["read_bytes"], MB, 1), num(m["needed"], MB, 1), num(amp), dec, share]
        lines.append("|" + "|".join(f" {c} " if c else " " for c in cells) + "|")
    return lines


def report(data: Path, label: str) -> str | None:
    rows = load(data, label)
    if not rows:
        return None
    med = medians(rows)
    days = sorted({r["day"] for r in rows}, key=lambda d: (d != GATE_DAY, d))
    out = [f"# Gate {label}", "", f"{len(rows)} rows; medians over rounds; {GATE_DAY} gates, other days are reported.", ""]
    for day in days:
        out += [f"## {day}{' (gating)' if day == GATE_DAY else ' (reported, not gating)'}", ""]
        out += gate_lines(med, day) + [""]
    out += ["## D9 diagnosis", ""] + d9_lines(med)
    return "\n".join(out) + "\n"


def main(argv: list[str]) -> int:
    from common import DATA

    label = argv[0]
    text = report(DATA, label)
    if text is None:
        print(f"{label}: no rows in {DATA / 'results.jsonl'}")
        return 1
    (DATA / f"gate-{label}.md").write_text(text)
    print(text, end="")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
