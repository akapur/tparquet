"""Three-way correctness of the gate files of one day (Task 4 of docs/plans/2026-11-22-P2-trade-store-gate.md).

    check_gate.py --day DAY [--source E] [--readset DIR] [--tickers T1,...,T10] [--membound CAP|none]

Every query of D6 but raw (full, cols3, ticker1 = the 4th ticker, tickers10 = each of the ten, one read each) is run
on each gate file DIR/<DAY>.<fmt>.parquet (default DATA/readset) and compared with the same query on E (default
DATA/<DAY>.E.arrow; never R), one child process per reader:
  pa_stock  PY_STOCK  Z256k           pq.read_table(columns, filters=pc.field("ticker") == t)
  pa_fork   PY_FORK   T256k, TS256k   the same
  cpp       TPQ_QUERY T256k, TS256k, Z256k   --compare-to E --oracle-format ipc (one process per query and ticker)
Python children run the query on E through pyarrow.dataset over the IPC file and compare with pa.Table.equals. Each
comparison prints one JSON line {"day", "reader", "file", "query", "rows", "equal"} (plus "detail": the first
differing column and row, on a mismatch); tickers10 is one line, equal when all ten are. A read of 0 rows is unequal
(a ticker in neither file nor E would otherwise compare equal), each ticker of tickers10 on its own. A Python child
first checks its pyarrow: `+tparquet` in pyarrow.__version__ for pa_fork, not for pa_stock. The run expects one line
per (reader, file, query) of the table above, 24 per day, and fails when any is missing or repeated.
Each child runs under `membound CAP` (default 40G; `none` for a caller that is itself under membound) after a check
that the user slice's MemoryCurrent + CAP <= 190 GiB. Exit 0 when every comparison is equal, 1 on any mismatch (all
comparisons still run), 2 when a child fails (137: over the cap; an Arrow error) and the run stops. A Python child
exits 3 on a mismatch, not 1, CPython's exit on an uncaught exception: a child that exits 1, even after an unequal
line, crashed, and its stderr is shown.
--tickers replaces tickers_<DAY>.json (a test's slice does not hold the day's tickers). PEAK_RSS_KIB is the last line.
The parent holds no table; run it with any harness venv."""

import argparse, json, os, resource, subprocess, sys, time
from pathlib import Path

B = Path(__file__).resolve().parent
ROOT = B.parents[2]
sys.path.insert(0, str(B))

PY_STOCK = os.environ.get("PY_STOCK", str(ROOT / "target/bench/venv-stock-cp314/bin/python"))
PY_FORK = os.environ.get("PY_FORK", str(ROOT / "target/cpp/venv-fork-cp314/bin/python"))
TPQ_QUERY = os.environ.get("TPQ_QUERY", str(ROOT / "target/cpp/build-tpq-query/tpq_query"))

SLICE_LIMIT_GIB = 190
PY_READERS = {"pa_stock": (PY_STOCK, ["Z256k"]), "pa_fork": (PY_FORK, ["T256k", "TS256k"])}
CPP_FILES = ["T256k", "TS256k", "Z256k"]
MISMATCH_RC = 3  # a Python child's exit on a mismatch; 1 is CPython's on an uncaught exception
QUERIES = ["full", "cols3", "ticker1", "tickers10"]


def query_args(query: str, tickers: list[str]) -> list[tuple[list[str] | None, str | None]]:
    """(columns, ticker) of each read of a query: None columns is every column, None ticker no filter."""
    from common import COLS3

    if query == "full":
        return [(None, None)]
    if query == "cols3":
        return [(COLS3, None)]
    if query == "ticker1":
        return [(None, tickers[3])]
    if query == "tickers10":
        return [(None, t) for t in tickers]
    raise ValueError(query)


def first_diff(got, want) -> str:
    """The first differing column and row of two unequal tables (the wording of tpq_query's report)."""
    import pyarrow.compute as pc

    if not got.schema.equals(want.schema, check_metadata=False):
        return f"schemas differ\n  file:   {got.schema}\n  oracle: {want.schema}"
    if got.num_rows != want.num_rows:
        return f"{got.num_rows} rows, oracle {want.num_rows}"
    for name in got.column_names:
        a, b = got[name], want[name]
        if a.equals(b):
            continue
        a, b = a.combine_chunks(), b.combine_chunks()
        same = pc.fill_null(pc.equal(a, b), False)
        both_null = pc.and_(pc.is_null(a), pc.is_null(b))
        row = pc.index(pc.or_(same, both_null), False).as_py()
        if row < 0:
            return f"column {name} differs, but no row does"
        return f"column {name}, row {row}: {a[row].as_py()!r}, oracle {b[row].as_py()!r}"
    return "Table.equals is false, but no column differs"


def expected_comparisons() -> list[tuple[str, str, str]]:
    """(reader, file, query) of every comparison of a day."""
    pairs = [(r, f) for r, (_, files) in PY_READERS.items() for f in files] + [("cpp", f) for f in CPP_FILES]
    return [(r, f, q) for r, f in pairs for q in QUERIES]


def child_main(reader: str, day: str, source: Path, readset: Path, tickers: list[str]) -> int:
    import pyarrow as pa
    import pyarrow.compute as pc
    import pyarrow.dataset as ds
    import pyarrow.parquet as pq

    if ("+tparquet" in pa.__version__) != (reader == "pa_fork"):
        print(f"{reader} needs {'forked' if reader == 'pa_fork' else 'stock'} pyarrow, got pyarrow {pa.__version__} "
              f"at {sys.executable}", flush=True)
        return 2
    oracle = ds.dataset(str(source), format="ipc")
    rc = 0
    for query in QUERIES:
        reads = query_args(query, tickers)
        out = {f: {"rows": 0, "equal": True, "detail": []} for f in PY_READERS[reader][1]}
        for cols, t in reads:
            flt = None if t is None else pc.field("ticker") == t
            want = oracle.to_table(columns=cols, filter=flt)
            for f in out:
                got = pq.read_table(str(readset / f"{day}.{f}.parquet"), columns=cols, filters=flt)
                out[f]["rows"] += got.num_rows
                same = got.equals(want)
                if not same or got.num_rows == 0:
                    out[f]["equal"] = False
                    out[f]["detail"].append((f"ticker {t}: " if t else "")
                                            + (first_diff(got, want) if not same else "0 rows in file and oracle"))
                del got
            del want
        for f, r in out.items():
            line = {"day": day, "reader": reader, "file": f, "query": query, "rows": r["rows"], "equal": r["equal"]}
            if not r["equal"]:
                line["detail"] = "; ".join(r["detail"])
                rc = MISMATCH_RC
            print(json.dumps(line), flush=True)
    print("PEAK_RSS_KIB", resource.getrusage(resource.RUSAGE_SELF).ru_maxrss, flush=True)
    return rc


def slice_memory_current() -> int:
    out = subprocess.run(["systemctl", "show", f"user-{os.getuid()}.slice", "-p", "MemoryCurrent", "--value"],
                         capture_output=True, text=True, check=True).stdout.strip()
    return int(out)


def cap_bytes(cap: str) -> int:
    units = {"K": 1 << 10, "M": 1 << 20, "G": 1 << 30, "T": 1 << 40}
    return int(float(cap[:-1]) * units[cap[-1]]) if cap[-1] in units else int(cap)


def bounded(argv: list[str], args, what: str) -> subprocess.CompletedProcess:
    if args.membound != "none":
        cur = slice_memory_current()
        if cur + cap_bytes(args.membound) > SLICE_LIMIT_GIB << 30:
            print(f"STOP {args.day} {what}: MemoryCurrent {cur / (1 << 30):.1f} GiB + cap {args.membound} "
                  f"> {SLICE_LIMIT_GIB} GiB", flush=True)
            sys.exit(2)
        argv = ["membound", args.membound] + argv
    return subprocess.run(argv, capture_output=True, text=True)


def fail(args, what: str, p: subprocess.CompletedProcess, t0: float) -> None:
    print(f"CHILD FAILED {args.day} {what} rc={p.returncode} after {time.perf_counter() - t0:.0f}s"
          f"{' (over the membound cap)' if p.returncode == 137 else ''}\n{p.stdout[-2000:]}\n{p.stderr[-4000:]}",
          flush=True)
    sys.exit(2)


def run_py(reader: str, args, tickers: list[str]) -> list[dict]:
    argv = [PY_READERS[reader][0], "-u", str(Path(__file__).resolve()), "--child", reader, "--day", args.day,
            "--source", str(args.source), "--readset", str(args.readset), "--tickers", ",".join(tickers)]
    t0 = time.perf_counter()
    p = bounded(argv, args, reader)
    lines = []
    for ln in p.stdout.splitlines():
        if ln.startswith("{"):
            lines.append(json.loads(ln))
            print(ln, flush=True)
        else:
            print(f"  [{reader}] {ln}", flush=True)
    if p.returncode not in (0, MISMATCH_RC) or (p.returncode == MISMATCH_RC and all(r["equal"] for r in lines)):
        fail(args, reader, p, t0)
    print(f"  [{reader}] {time.perf_counter() - t0:.0f}s", flush=True)
    return lines


def run_cpp(fmt: str, query: str, args, tickers: list[str]) -> dict:
    line = {"day": args.day, "reader": "cpp", "file": fmt, "query": query, "rows": 0, "equal": True}
    detail = []
    for cols, t in query_args(query, tickers):
        argv = [TPQ_QUERY, "--file", str(args.readset / f"{args.day}.{fmt}.parquet"),
                "--compare-to", str(args.source), "--oracle-format", "ipc"]
        if cols:
            argv += ["--columns", ",".join(cols)]
        if t is not None:
            argv += ["--ticker", t]
        t0 = time.perf_counter()
        p = bounded(argv, args, f"cpp {fmt} {query}")
        mismatch = [ln for ln in p.stderr.splitlines() if ln.startswith("mismatch: ")]
        if p.returncode == 0:
            rows = json.loads(p.stdout.strip().splitlines()[-1])["rows"]
            line["rows"] += rows
            if rows == 0:
                line["equal"] = False
                detail.append((f"ticker {t}: " if t else "") + "0 rows in file and oracle")
        elif p.returncode == 1 and mismatch:
            line["equal"] = False
            detail.append((f"ticker {t}: " if t else "") + mismatch[0][len("mismatch: "):])
        else:
            fail(args, f"cpp {fmt} {query}", p, t0)
    if detail:
        line["detail"] = "; ".join(detail)
    print(json.dumps(line), flush=True)
    return line


def main(args) -> int:
    from common import tickers as day_tickers

    tickers = args.tickers.split(",") if args.tickers else day_tickers(args.day)
    assert len(tickers) == 10, tickers
    print(f"CHECK {args.day} source={args.source} readset={args.readset} ticker1={tickers[3]} "
          f"tickers10={','.join(tickers)}", flush=True)
    lines = []
    for reader in PY_READERS:
        lines += run_py(reader, args, tickers)
    for fmt in CPP_FILES:
        t0 = time.perf_counter()
        for query in QUERIES:
            lines.append(run_cpp(fmt, query, args, tickers))
        print(f"  [cpp {fmt}] {time.perf_counter() - t0:.0f}s", flush=True)
    want = expected_comparisons()
    got = [(r["reader"], r["file"], r["query"]) for r in lines]
    for c in want:
        if c not in got:
            print("missing", *c, flush=True)
    for c in sorted(set(got)):
        if got.count(c) != (c in want):
            print(f"unexpected {got.count(c)} lines of", *c, flush=True)
    n_eq = sum(r["equal"] for r in lines)
    ok = sorted(got) == sorted(want) and n_eq == len(lines)
    print(f"SUMMARY {args.day} comparisons={len(lines)} expected={len(want)} equal={n_eq} {'PASS' if ok else 'FAIL'}",
          flush=True)
    print("PEAK_RSS_KIB", resource.getrusage(resource.RUSAGE_SELF).ru_maxrss, flush=True)
    return 0 if ok else 1


def parse(argv):
    from common import DATA

    ap = argparse.ArgumentParser()
    ap.add_argument("--day", required=True)
    ap.add_argument("--source", type=Path, help="E (default DATA/<DAY>.E.arrow)")
    ap.add_argument("--readset", type=Path, default=DATA / "readset")
    ap.add_argument("--tickers", default="", help="ten comma-separated tickers (default tickers_<DAY>.json)")
    ap.add_argument("--membound", default="40G", help="cap of each child, or none")
    ap.add_argument("--child", choices=list(PY_READERS))
    a = ap.parse_args(argv)
    a.source = a.source or DATA / f"{a.day}.E.arrow"
    return a


if __name__ == "__main__":
    a = parse(sys.argv[1:])
    if a.child:
        sys.exit(child_main(a.child, a.day, a.source, a.readset, a.tickers.split(",")))
    sys.exit(main(a))
