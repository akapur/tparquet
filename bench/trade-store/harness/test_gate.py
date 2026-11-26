"""gate.py (D8, D9 of docs/plans/2026-11-22-P2-trade-store-gate.md) on a synthetic results.jsonl with known medians:
- each of G1-G5 prints its measured ratio and PASS or FAIL; G3 exactly at its limit 1.00 passes, at 1.01 fails;
- the D9 table has a row per (day, fmt, query, reader) with the median wall, CPU, disk bytes and read_bytes, the read
  amplification (median disk / needed) and, for full and cols3, the decode-only time and the I/O share;
- rows of another label, rows with an error and superseded rows (an earlier row of the same key) do not count;
- the report is written to DATA/gate-<label>.md as printed; a gate whose figures are missing is MISSING, not PASS.
Runs as a script (make -C bench/trade-store harness-test) or under pytest, gate.py in the same interpreter."""

import json, os, re, subprocess, sys, tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
GATE_DAY = "2026-10-26"
LABEL = "hdd-4M-t"


def rows_for(walls: dict, day: str = GATE_DAY) -> list[dict]:
    """walls: (fmt, query, reader) -> wall of each of three rounds; disk is 10x the wall in MB, needed 1e7 bytes."""
    out = []
    for (fmt, query, reader), ws in walls.items():
        for rnd, w in enumerate(ws):
            out.append({"label": LABEL, "day": day, "fmt": fmt, "query": query, "reader": reader, "round": rnd,
                        "wall": w, "cpu": 2 * w, "disk": int(w * 1e7), "read_bytes": int(w * 1e6), "needed": 10**7,
                        "error": None, "timeout": False})
    return out


def base_walls(t_tickers10: float) -> dict:
    """Medians: G1 2.1/2.0, G2 1.2/1.0, G3 t_tickers10/4.0, G4 2.0/2.1, G5 full 0.05, cols3 0.2, ticker1 0, tickers10."""
    m = {("Z256k", "full", "pa"): 2.0, ("Z256k", "cols3", "pa"): 1.0, ("Z256k", "tickers10", "pa"): 4.0,
         ("T256k", "full", "pa"): 2.1, ("T256k", "cols3", "pa"): 1.2, ("T256k", "ticker1", "pa"): 0.5,
         ("T256k", "tickers10", "pa"): t_tickers10, ("TS256k", "full", "pa"): 2.0,
         ("T256k", "full", "cpp"): 2.0, ("T256k", "cols3", "cpp"): 1.0, ("T256k", "ticker1", "cpp"): 0.5,
         ("T256k", "tickers10", "cpp"): t_tickers10,
         ("T256k", "full", "pa_dec"): 1.0, ("T256k", "full", "cpp_dec"): 0.5}
    # three rounds: an outlier on each side, so the median is the middle value and not the mean
    return {k: [v / 2, v, v * 10] for k, v in m.items()}


def run_gate(rows: list[dict]) -> tuple[int, str, Path]:
    d = Path(tempfile.mkdtemp())
    (d / "results.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    p = subprocess.run([sys.executable, "-u", str(HERE / "gate.py"), LABEL], capture_output=True, text=True,
                       env={**os.environ, "DATA": str(d)})
    return p.returncode, p.stdout + p.stderr, d


def gate_line(out: str, g: str, extra: str = "") -> str:
    lines = [l for l in out.splitlines() if l.startswith(f"{g} {GATE_DAY} ") and extra in l]
    assert len(lines) == 1, (g, extra, out)
    return lines[0]


def check_line(out: str, g: str, ratio: str, verdict: str, extra: str = "") -> None:
    line = gate_line(out, g, extra)
    assert re.search(rf" ratio {re.escape(ratio)} .*{verdict}$", line), (g, ratio, verdict, line)


def test_gate_at_limit() -> None:
    noise = [{**r, "label": "other"} for r in rows_for({("T256k", "full", "pa"): [99.0] * 3})]
    broken = [{**r, "round": 9, "wall": None, "error": "exit 1: boom"} for r in rows_for({("Z256k", "full", "pa"): [99.0]})]
    superseded = rows_for({("Z256k", "cols3", "pa"): [50.0]})
    rows = superseded + rows_for(base_walls(4.0)) + noise + broken
    rc, out, d = run_gate(rows)
    assert rc == 0, out
    check_line(out, "G1", "1.050", "PASS")
    check_line(out, "G2", "1.200", "FAIL")
    check_line(out, "G3", "1.000", "PASS")
    check_line(out, "G4", "0.952", "PASS")
    check_line(out, "G5", "0.050", "PASS", " full ")
    check_line(out, "G5", "0.200", "FAIL", " cols3 ")
    check_line(out, "G5", "0.000", "PASS", " ticker1 ")
    check_line(out, "G5", "0.000", "PASS", " tickers10 ")
    assert f"GATE {GATE_DAY} G1-G5 FAIL" in out, out
    # D9: | day | fmt | query | reader | n | wall | cpu | disk MB | read MB | needed MB | amp | dec | io share |
    assert f"| {GATE_DAY} | T256k | full | pa | 3 | 2.100 | 4.200 | 21.0 | 2.1 | 10.0 | 2.100 | 1.000 | 0.524 |" in out, out
    assert f"| {GATE_DAY} | T256k | full | cpp | 3 | 2.000 | 4.000 | 20.0 | 2.0 | 10.0 | 2.000 | 0.500 | 0.750 |" in out, out
    assert f"| {GATE_DAY} | T256k | ticker1 | pa | 3 | 0.500 | 1.000 | 5.0 | 0.5 | 10.0 | 0.500 | | |" in out, out
    assert f"| {GATE_DAY} | Z256k | full | pa | 3 | 2.000 |" in out, "the error row does not count"
    report = (d / f"gate-{LABEL}.md").read_text()
    assert report.strip() == out.strip(), "the report file is what was printed"
    print("gate at limit OK")


def test_gate_over_limit() -> None:
    rc, out, _ = run_gate(rows_for(base_walls(4.04)))
    assert rc == 0, out
    check_line(out, "G3", "1.010", "FAIL")
    print("gate over limit OK")


def test_gate_missing() -> None:
    walls = {k: v for k, v in base_walls(4.0).items() if k != ("TS256k", "full", "pa")}
    rows = rows_for(walls) + rows_for(base_walls(4.0), day="2018-06-13")
    rc, out, _ = run_gate(rows)
    assert rc == 0, out
    assert gate_line(out, "G4").endswith("MISSING"), out
    assert f"GATE {GATE_DAY} G1-G5 FAIL" in out, out
    assert any(l.startswith("G3 2018-06-13 ") and l.endswith("PASS") for l in out.splitlines()), "2018 is reported"
    assert "GATE 2018-06-13 (reported, not gating) G1-G5 FAIL" in out, out
    print("gate missing figure OK")


if __name__ == "__main__":
    test_gate_at_limit()
    test_gate_over_limit()
    test_gate_missing()
