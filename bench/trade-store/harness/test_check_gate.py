"""Task 4 of docs/plans/2026-11-22-P2-trade-store-gate.md, on Task 3's small files: the first 200,000 rows of
DATA/2018-06-13.E.arrow are written as E_small.arrow into tmp_path, write_gate_files.py --rows 200000 writes the gate
files from the same rows, and check_gate.py --source E_small.arrow --readset tmp_path compares every query of D6 but
raw, for each (reader, file) pair, to E_small:
- every comparison is equal: 24 JSON lines (4 queries x 6 reader-file pairs), each "equal": true, exit 0;
- with one price_e6 value changed in a copy of E (a row of the ticker1 ticker, so every query holds it), the checker
  exits 1, every comparison is unequal, and its report names price_e6 and the row;
- a ticker in neither the files nor E (as ticker1, so also one of tickers10) makes ticker1 and tickers10 unequal for
  every pair, "0 rows" in the detail, though tickers10's other tickers have rows; full and cols3 stay equal; exit 1;
- a run that lost a comparison line (PY_STOCK wrapped to drop pa_stock's cols3 line) prints SUMMARY ... FAIL, names
  the missing comparison and exits 1, though every line it has is equal;
- PY_STOCK set to the forked pyarrow, or PY_FORK to the stock one, stops the run (exit 2) on the child's check of
  its pyarrow version (`+tparquet` marks the fork);
- a child that prints an unequal line and then raises (exit 1, CPython's for an uncaught exception) is a failed
  child, not a mismatch: the run stops (exit 2) and shows its traceback;
- a child that prints only equal lines (all four of pa_stock's) and exits 3, a mismatch's exit, is a failed child:
  the run stops (exit 2) with no SUMMARY, though without that check its lines and the other children's would PASS.
The day's tickers_<day>.json tickers are not in a 200,000-row slice, so --tickers passes ten tickers of the slice.
test_check_gate writes the files once and runs each case on them; a failed case does not stop the others.
Runs as a script (make -C bench/trade-store harness-test) or under pytest (tmp_path), in PY_FORK (write_gate_files.py's
parent reads PCODEC footers): run as a script by another interpreter, it re-executes itself with PY_FORK. The
children run without membound (--membound none): make harness-test's membound bounds them."""

import json, os, subprocess, sys, tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PY_FORK = os.environ.get("PY_FORK", str(ROOT / "target/cpp/venv-fork-cp314/bin/python"))
PY_STOCK = os.environ.get("PY_STOCK", str(ROOT / "target/bench/venv-stock-cp314/bin/python"))
DAY = "2018-06-13"
ROWS = 200_000
PAIRS = {("pa_stock", "Z256k"), ("pa_fork", "T256k"), ("pa_fork", "TS256k"),
         ("cpp", "T256k"), ("cpp", "TS256k"), ("cpp", "Z256k")}
QUERIES = {"full", "cols3", "ticker1", "tickers10"}
ABSENT = "NO.SUCH.TICKER"
CRASH = "the child crashed after a mismatch"
CRASH_CHILD = f"""import json
print(json.dumps({{"day": "{DAY}", "reader": "pa_stock", "file": "Z256k", "query": "full", "rows": 1, "equal": False,
                  "detail": "column price_e6, row 0: 1, oracle 2"}}), flush=True)
raise RuntimeError("{CRASH}")
"""

if __name__ == "__main__":
    import pyarrow

    if "+tparquet" not in pyarrow.__version__:
        os.execv(PY_FORK, [PY_FORK, "-u", __file__])

import pyarrow as pa
import pyarrow.compute as pc

sys.path.insert(0, str(HERE))

from check_gate import MISMATCH_RC

EQUAL_RC3_CHILD = f"""import json, sys
for q in {sorted(QUERIES)!r}:
    print(json.dumps({{"day": "{DAY}", "reader": "pa_stock", "file": "Z256k", "query": q, "rows": 1, "equal": True}}),
          flush=True)
sys.exit({MISMATCH_RC})
"""


def check(source: Path, readset: Path, tickers: list[str], **env: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, "-u", str(HERE / "check_gate.py"), "--day", DAY, "--source", str(source),
                           "--readset", str(readset), "--tickers", ",".join(tickers), "--membound", "none"],
                          capture_output=True, text=True, env={**os.environ, "PY_STOCK": PY_STOCK, "PY_FORK": PY_FORK,
                                                               **env})


def comparisons(stdout: str) -> list[dict]:
    rows = [json.loads(ln) for ln in stdout.splitlines() if ln.startswith("{")]
    assert {(r["reader"], r["file"], r["query"]) for r in rows} == {(r, f, q) for r, f in PAIRS for q in QUERIES}, rows
    assert len(rows) == 24, rows
    return rows


def write_ipc(t: pa.Table, path: Path) -> None:
    with pa.ipc.new_file(str(path), t.schema) as w:
        w.write_table(t)


def setup(tmp_path: Path) -> tuple[pa.Table, Path, list[str]]:
    """E_small.arrow and the gate files in tmp_path; ten tickers of the slice, tickers[3] being ticker1."""
    from common import load_source

    e = load_source(DAY).slice(0, ROWS)
    source = tmp_path / "E_small.arrow"
    write_ipc(e, source)
    p = subprocess.run([sys.executable, "-u", str(HERE / "write_gate_files.py"), "--day", DAY, "--rows", str(ROWS),
                        "--out", str(tmp_path), "--membound", "none"], capture_output=True, text=True)
    assert p.returncode == 0, f"write_gate_files rc={p.returncode}\n{p.stdout}\n{p.stderr}"
    ticks = pc.unique(e["ticker"]).to_pylist()
    assert len(ticks) >= 10, ticks
    return e, source, ticks[:: len(ticks) // 10][:10]  # spread over the slice


def case_equal_and_changed(tmp_path: Path, e: pa.Table, source: Path, tickers: list[str]) -> None:
    p = check(source, tmp_path, tickers)
    assert p.returncode == 0, f"rc={p.returncode}\n{p.stdout}\n{p.stderr}"
    rows = comparisons(p.stdout)
    assert all(r["equal"] is True for r in rows), [r for r in rows if r["equal"] is not True]
    assert all(r["rows"] > 0 for r in rows), [r for r in rows if r["rows"] <= 0]
    assert {r["rows"] for r in rows if r["query"] == "full"} == {ROWS}, rows
    assert f"SUMMARY {DAY} comparisons=24 expected=24 equal=24 PASS" in p.stdout, p.stdout

    # One price_e6 value changed, in the run of ticker1, so full, cols3, ticker1 and tickers10 all hold it.
    row = pc.index(e["ticker"], tickers[3]).as_py() + 1
    assert e["ticker"][row].as_py() == tickers[3]
    price = e["price_e6"].combine_chunks().to_numpy(zero_copy_only=False).copy()
    price[row] += 1
    bad = tmp_path / "E_bad.arrow"
    write_ipc(e.set_column(e.schema.get_field_index("price_e6"), e.schema.field("price_e6"), pa.array(price)), bad)
    p = check(bad, tmp_path, tickers)
    assert p.returncode == 1, f"rc={p.returncode}\n{p.stdout}\n{p.stderr}"
    rows = comparisons(p.stdout)
    assert all(r["equal"] is False for r in rows), [r for r in rows if r["equal"] is not False]
    assert all("price_e6" in r["detail"] for r in rows), [r for r in rows if "price_e6" not in r["detail"]]
    full = [r for r in rows if r["query"] == "full"]
    assert all(f"row {row}" in r["detail"] for r in full), full
    print(f"check_gate on {ROWS:,} rows: 24 comparisons equal; a changed price_e6 at row {row} is named by all 24, OK")


def case_absent_ticker(tmp_path: Path, source: Path, tickers: list[str]) -> None:
    p = check(source, tmp_path, tickers[:3] + [ABSENT] + tickers[4:])
    assert p.returncode == 1, f"rc={p.returncode}\n{p.stdout}\n{p.stderr}"
    rows = comparisons(p.stdout)
    eq = [r for r in rows if r["query"] in ("full", "cols3")]
    assert all(r["equal"] is True for r in eq), eq
    ne = [r for r in rows if r["query"] in ("ticker1", "tickers10")]
    assert all(r["equal"] is False and f"ticker {ABSENT}: 0 rows" in r["detail"] for r in ne), ne
    assert all(r["rows"] > 0 for r in ne if r["query"] == "tickers10"), ne  # the other nine hide nothing
    print(f"check_gate: a ticker in neither file nor E fails ticker1 and tickers10 for all 6 pairs, OK")


def case_lost_line(tmp_path: Path, source: Path, tickers: list[str]) -> None:
    lossy = tmp_path / "py_lossy.sh"
    lossy.write_text(f"#!/bin/sh\n'{PY_STOCK}' \"$@\" | grep -v '\"query\": \"cols3\"'\n")
    lossy.chmod(0o755)
    p = check(source, tmp_path, tickers, PY_STOCK=str(lossy))
    assert p.returncode == 1, f"rc={p.returncode}\n{p.stdout}\n{p.stderr}"
    rows = [json.loads(ln) for ln in p.stdout.splitlines() if ln.startswith("{")]
    assert len(rows) == 23 and all(r["equal"] is True for r in rows), rows
    assert f"SUMMARY {DAY} comparisons=23 expected=24 equal=23 FAIL" in p.stdout, p.stdout
    assert "missing pa_stock Z256k cols3" in p.stdout, p.stdout
    print("check_gate: a run that lost a comparison line fails, OK")


def case_wrong_interpreter(tmp_path: Path, source: Path, tickers: list[str]) -> None:
    for env, reader, want in (({"PY_STOCK": PY_FORK}, "pa_stock", "stock"),
                              ({"PY_FORK": PY_STOCK}, "pa_fork", "forked")):
        p = check(source, tmp_path, tickers, **env)
        assert p.returncode == 2, f"{env}: rc={p.returncode}\n{p.stdout}\n{p.stderr}"
        assert f"{reader} needs {want} pyarrow, got pyarrow " in p.stdout, f"{env}:\n{p.stdout}"
        assert f"CHILD FAILED {DAY} {reader} rc=2" in p.stdout, f"{env}:\n{p.stdout}"
    print("check_gate: PY_STOCK on the fork and PY_FORK on stock pyarrow each stop the run, OK")


def case_crashed_child(tmp_path: Path, source: Path, tickers: list[str]) -> None:
    child = tmp_path / "crash_child.py"
    child.write_text(CRASH_CHILD)
    crash = tmp_path / "py_crash.sh"
    crash.write_text(f"#!/bin/sh\nexec '{PY_STOCK}' -u '{child}'\n")
    crash.chmod(0o755)
    p = check(source, tmp_path, tickers, PY_STOCK=str(crash))
    assert p.returncode == 2, f"rc={p.returncode}\n{p.stdout}\n{p.stderr}"
    assert f"CHILD FAILED {DAY} pa_stock rc=1" in p.stdout, p.stdout
    assert "Traceback (most recent call last)" in p.stdout and f"RuntimeError: {CRASH}" in p.stdout, p.stdout
    assert "SUMMARY" not in p.stdout, p.stdout  # the run stopped
    print("check_gate: a child that crashes after an unequal line stops the run with its traceback, OK")


def case_equal_lines_mismatch_rc(tmp_path: Path, source: Path, tickers: list[str]) -> None:
    child = tmp_path / "equal_rc3_child.py"
    child.write_text(EQUAL_RC3_CHILD)
    wrap = tmp_path / "py_equal_rc3.sh"
    wrap.write_text(f"#!/bin/sh\nexec '{PY_STOCK}' -u '{child}'\n")
    wrap.chmod(0o755)
    p = check(source, tmp_path, tickers, PY_STOCK=str(wrap))
    assert p.returncode == 2, f"rc={p.returncode}\n{p.stdout}\n{p.stderr}"
    assert f"CHILD FAILED {DAY} pa_stock rc={MISMATCH_RC}" in p.stdout, p.stdout
    assert "SUMMARY" not in p.stdout, p.stdout  # the run stopped, no PASS
    print(f"check_gate: a child that exits {MISMATCH_RC} with only equal lines stops the run, OK")


def test_check_gate(tmp_path: Path) -> None:
    e, source, tickers = setup(tmp_path)
    failed = []
    for name, case in (("equal_and_changed", lambda: case_equal_and_changed(tmp_path, e, source, tickers)),
                       ("absent_ticker", lambda: case_absent_ticker(tmp_path, source, tickers)),
                       ("lost_line", lambda: case_lost_line(tmp_path, source, tickers)),
                       ("wrong_interpreter", lambda: case_wrong_interpreter(tmp_path, source, tickers)),
                       ("crashed_child", lambda: case_crashed_child(tmp_path, source, tickers)),
                       ("equal_lines_mismatch_rc", lambda: case_equal_lines_mismatch_rc(tmp_path, source, tickers))):
        try:
            case()
        except AssertionError as x:
            failed.append(name)
            print(f"FAIL {name}: {str(x)[-3000:]}", flush=True)
    assert not failed, f"failed cases: {failed}"


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as d:
        test_check_gate(Path(d))
