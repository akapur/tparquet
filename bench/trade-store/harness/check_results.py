"""check_results.py [--partial] LABEL...  -- prints OK and the row count, or every problem and exit 1."""

import json
import statistics
import sys
from collections import defaultdict
from pathlib import Path

B = Path(__file__).resolve().parent
sys.path.insert(0, str(B))

from common import DATA  # noqa: E402
from readbench import GAP_MIN, expected_combos  # noqa: E402

GIB_KIB = 1 << 20
RSS_GATE_KIB = {"2026-10-26": 16 * GIB_KIB, "2018-06-13": 6 * GIB_KIB}
COLD_FRACTION = 0.95
KEY_FIELDS = ("label", "day", "fmt", "query", "reader", "round")


def combo(r: dict) -> tuple[str, str, str, str]:
    return r["day"], r["fmt"], r["query"], r["reader"]


def copies_layout(r: dict) -> bool:
    return "round" in r and "gap_bytes" in r and "filler_bytes" in r


def key(r: dict) -> str:
    return " ".join(str(r[k]) for k in KEY_FIELDS)


def order_ok(round_rows: list[dict]) -> bool:
    """Orders are 0..N-1 across all days (one invocation) or 0..n-1 within every day (one invocation per day)."""
    if sorted(r["order"] for r in round_rows) == list(range(len(round_rows))):
        return True
    by_day = defaultdict(list)
    for r in round_rows:
        by_day[r["day"]].append(r["order"])
    return all(sorted(o) == list(range(len(o))) for o in by_day.values())


def label_problems(label: str, rows: list[dict], partial: bool) -> list[str]:
    problems = []
    rounds = 1 + max(r["round"] for r in rows)
    by_round = defaultdict(list)
    for r in rows:
        by_round[r["round"]].append(r)
    for rnd in range(rounds):
        if not order_ok(by_round[rnd]):
            orders = sorted(r["order"] for r in by_round[rnd])
            problems.append(f"{label} round {rnd}: order values {orders} are neither 0..N-1 pooled nor 0..n-1 per day")
    present = {combo(r) for r in rows}
    for rnd in range(rounds):
        have = {combo(r) for r in by_round[rnd]}
        problems += [f"{label} round {rnd}: missing {m}" for m in sorted(present - have)]
    if not partial:
        for day in sorted({r["day"] for r in rows}):
            have = {c[1:] for c in present if c[0] == day}
            problems += [f"{label} {day}: missing {m}" for m in sorted(expected_combos() - have)]
    gaps = [r["gap_bytes"] for r in rows]
    fillers = [r["filler_bytes"] for r in rows if r["filler_bytes"] > 0]
    print(
        f"{label}: {rounds} rounds; gap_bytes min {min(gaps):,} median {statistics.median(gaps):,.0f} max {max(gaps):,}; "
        f"filler_bytes > 0 on {len(fillers)} rows, sum {sum(fillers):,}"
    )
    return problems


def row_problems(r: dict) -> list[str]:
    problems = []
    if r["settle_timeout"]:
        problems.append(f"settle_timeout: {key(r)}")
    if r["timeout"]:
        problems.append(f"timeout: {key(r)}")
    if r["error"] is not None:
        problems.append(f"error: {key(r)}: {r['error']}")
    if r["gap_bytes"] < GAP_MIN:
        problems.append(f"gap: {key(r)}: gap_bytes {r['gap_bytes']} < GAP_MIN {GAP_MIN}")
    if r["disk"] is not None and r["disk"] < COLD_FRACTION * r["needed"]:
        problems.append(f"coldness: {key(r)}: disk {r['disk']} < {COLD_FRACTION} x needed {r['needed']}")
    if r["rss_peak_kib"] > RSS_GATE_KIB[r["day"]]:
        problems.append(f"rss: {key(r)}: rss_peak_kib {r['rss_peak_kib']} > {RSS_GATE_KIB[r['day']]}")
    return problems


def main(argv: list[str]) -> int:
    partial = "--partial" in argv
    labels = [a for a in argv if a != "--partial"]
    all_rows = [json.loads(l) for l in (DATA / "results.jsonl").read_text().splitlines() if l.strip()]
    problems = []
    latest = {}
    for r in all_rows:
        if r["label"] not in labels:
            continue
        if not copies_layout(r):
            problems.append(f"row without round, gap_bytes or filler_bytes (old layout): {r['label']} {' '.join(combo(r))}")
            continue
        latest[key(r)] = r
    rows = list(latest.values())
    superseded = sum(r["label"] in labels and copies_layout(r) for r in all_rows) - len(rows)
    for label in labels:
        label_rows = [r for r in rows if r["label"] == label]
        if label_rows:
            problems += label_problems(label, label_rows, partial)
        else:
            problems.append(f"{label}: no rows")
    results = defaultdict(set)
    for r in rows:
        problems += row_problems(r)
        if r["query"] != "raw" and r["result"] is not None:
            results[(r["label"], r["day"], r["query"])].add(json.dumps(r["result"]))
    for (label, day, query), vals in sorted(results.items()):
        if len(vals) > 1:
            problems.append(f"mismatch: {label} {day} {query}: results {sorted(vals)}")
    for p in problems:
        print(p)
    if problems:
        print(f"FAIL {len(problems)} problems in {len(rows)} rows ({superseded} superseded rows skipped)")
        return 1
    print(f"OK {len(rows)} rows ({superseded} superseded rows skipped)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
