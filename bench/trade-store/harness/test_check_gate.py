"""Task 4 of docs/plans/2026-11-22-P2-trade-store-gate.md, on Task 3's small files: the first 200,000 rows of
DATA/2018-06-13.E.arrow are written as E_small.arrow into tmp_path, write_gate_files.py --rows 200000 writes the gate
files from the same rows, and check_gate.py --source E_small.arrow --readset tmp_path compares every query of D6 but
raw, for each (reader, file) pair, to E_small:
- every comparison is equal: 24 JSON lines (4 queries x 6 reader-file pairs), each "equal": true, exit 0;
- with one price_e6 value changed in a copy of E (a row of the ticker1 ticker, so every query holds it), the checker
  exits 1, every comparison is unequal, and its report names price_e6 and the row.
The day's tickers_<day>.json tickers are not in a 200,000-row slice, so --tickers passes ten tickers of the slice.
Runs in PY_FORK (write_gate_files.py's parent reads PCODEC footers): run by another interpreter, it re-executes
itself with PY_FORK. The children run without membound (--membound none): make harness-test's membound bounds them."""

import json, os, subprocess, sys, tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PY_FORK = os.environ.get("PY_FORK", str(ROOT / "target/cpp/venv-fork-cp314/bin/python"))
DAY = "2018-06-13"
ROWS = 200_000
PAIRS = {("pa_stock", "Z256k"), ("pa_fork", "T256k"), ("pa_fork", "TS256k"),
         ("cpp", "T256k"), ("cpp", "TS256k"), ("cpp", "Z256k")}
QUERIES = {"full", "cols3", "ticker1", "tickers10"}

if __name__ == "__main__":
    import pyarrow

    if "+tparquet" not in pyarrow.__version__:
        os.execv(PY_FORK, [PY_FORK, "-u", __file__])

import pyarrow as pa
import pyarrow.compute as pc

sys.path.insert(0, str(HERE))


def check(source: Path, readset: Path, tickers: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, "-u", str(HERE / "check_gate.py"), "--day", DAY, "--source", str(source),
                           "--readset", str(readset), "--tickers", ",".join(tickers), "--membound", "none"],
                          capture_output=True, text=True)


def comparisons(stdout: str) -> list[dict]:
    rows = [json.loads(ln) for ln in stdout.splitlines() if ln.startswith("{")]
    assert {(r["reader"], r["file"], r["query"]) for r in rows} == {(r, f, q) for r, f in PAIRS for q in QUERIES}, rows
    assert len(rows) == 24, rows
    return rows


def write_ipc(t: pa.Table, path: Path) -> None:
    with pa.ipc.new_file(str(path), t.schema) as w:
        w.write_table(t)


def test_check_gate(tmp_path: Path) -> None:
    from common import load_source

    e = load_source(DAY).slice(0, ROWS)
    source = tmp_path / "E_small.arrow"
    write_ipc(e, source)
    p = subprocess.run([sys.executable, "-u", str(HERE / "write_gate_files.py"), "--day", DAY, "--rows", str(ROWS),
                        "--out", str(tmp_path), "--membound", "none"], capture_output=True, text=True)
    assert p.returncode == 0, f"write_gate_files rc={p.returncode}\n{p.stdout}\n{p.stderr}"

    ticks = pc.unique(e["ticker"]).to_pylist()
    assert len(ticks) >= 10, ticks
    tickers = ticks[:: len(ticks) // 10][:10]  # spread over the slice; tickers[3] is ticker1

    p = check(source, tmp_path, tickers)
    assert p.returncode == 0, f"rc={p.returncode}\n{p.stdout}\n{p.stderr}"
    rows = comparisons(p.stdout)
    assert all(r["equal"] is True for r in rows), [r for r in rows if r["equal"] is not True]
    assert all(r["rows"] > 0 for r in rows), [r for r in rows if r["rows"] <= 0]
    assert {r["rows"] for r in rows if r["query"] == "full"} == {ROWS}, rows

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


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as d:
        test_check_gate(Path(d))
