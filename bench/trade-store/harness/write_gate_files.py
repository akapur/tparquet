"""The gate files of one day and writer parity (D4, D5 of docs/plans/2026-11-22-P2-trade-store-gate.md).

    write_gate_files.py --day DAY [--rows N] [--out DIR] [--membound CAP|none] [--keep-rs] [--ts-target ROWS]

Writes, from E = DATA/<DAY>.E.arrow (load_source; the first N rows with --rows), into DIR (default DATA/readset):
  <DAY>.T256k_rs.parquet  PY_TPQ: the tparquet Rust writer, the T256k spec of shortlist.json (policy auto, level 8,
                          base zstd(9), 262,144-row groups); its per-column codecs are the codec map
  <DAY>.Z256k.parquet     PY_STOCK: the Z256k spec of shortlist.json, by write_spec of make_formats.py
  <DAY>.T256k.parquet     PY_FORK: pq.write_table with the codec map (PCODEC level 8, else zstd 9 with dictionary),
                          V2 pages, 1 MiB pages, 20,000-row page limit, 1 MiB dictionary pages, page index, stats
  <DAY>.TS256k.parquet    PY_FORK: the same options, row groups g_snapped(ticker_runs(E), --ts-target)
                          (default 262,144; a smaller target, for a test, gives many groups on a small slice)
one child process per file, each in its own interpreter under `membound CAP` (default 48G; `none` for a caller that
is itself under membound, since nesting is forbidden). Before each bounded child it checks that the user slice's
MemoryCurrent + CAP <= 190 GiB. A child that fails (137: over the cap) stops the run.

Prints the four sizes, the codec map, and `PARITY DAY ratio=<T256k/T256k_rs> PASS|FAIL T256k=<n> T256k_rs=<n>`
(PASS when T256k <= 1.01 x T256k_rs). On PASS the T256k_rs file is deleted unless --keep-rs; on FAIL it is kept, the
per-column compressed bytes of both files are printed, and the exit code is 3. PEAK_RSS_KIB is the last line.
Run the parent with PY_FORK (it reads PCODEC footers); it holds no table."""

import argparse, importlib.util, json, os, resource, subprocess, sys, time, types
from pathlib import Path

B = Path(__file__).resolve().parent
ROOT = B.parents[2]
sys.path.insert(0, str(B))

PY_STOCK = os.environ.get("PY_STOCK", str(ROOT / "target/bench/venv-stock-cp314/bin/python"))
PY_FORK = os.environ.get("PY_FORK", str(ROOT / "target/cpp/venv-fork-cp314/bin/python"))
PY_TPQ = os.environ.get("PY_TPQ", str(Path.home() / "tmp/fmtbench-venv/bin/python"))

RG = 262144
PARITY_LIMIT = 1.01
SLICE_LIMIT_GIB = 190
# Order matters: T256k_rs gives the codec map that T256k and TS256k use.
FORMATS = {"T256k_rs": PY_TPQ, "Z256k": PY_STOCK, "T256k": PY_FORK, "TS256k": PY_FORK}


def _make_formats():
    """make_formats.py imports tparquet at module level; only PY_TPQ has it. The children of the other venvs and the
    parent use only its pyarrow code (write_spec's pyarrow branch, ticker_runs, g_snapped, col_bytes), so an empty
    tparquet module stands in."""
    if importlib.util.find_spec("tparquet") is None:
        sys.modules["tparquet"] = types.ModuleType("tparquet")
    import make_formats

    return make_formats


def fork_options(table, codec_map: dict[str, str]) -> dict:
    """D4: the pq.write_table options of T256k and TS256k (arrow-rs's defaults that the Rust writer used)."""
    pcodec = [c for c in table.column_names if codec_map[c] == "PCODEC"]
    return {
        "compression": {c: "pcodec" if c in pcodec else "zstd" for c in table.column_names},
        "compression_level": {c: 8 if c in pcodec else 9 for c in table.column_names},
        "use_dictionary": [c for c in table.column_names if c not in pcodec],
        "data_page_version": "2.0",
        "data_page_size": 1 << 20,
        "max_rows_per_page": 20000,
        "dictionary_pagesize_limit": 1 << 20,
        "write_page_index": True,
        "write_statistics": True,
    }


def child_main(fmt: str, day: str, rows: int, out: Path, codec_json: str, ts_target: int = RG) -> None:
    import pyarrow.parquet as pq

    from common import load_source

    src = load_source(day)
    if rows:
        src = src.slice(0, rows)
    path = out / f"{day}.{fmt}.parquet"
    shortlist = json.loads((B / "shortlist.json").read_text())
    t0 = time.perf_counter()
    if fmt == "T256k_rs":
        import tparquet as tpq

        _make_formats().write_spec(src, path, shortlist["T256k"]["spec"])
        codecs = tpq.ParquetFile(str(path)).metadata.codecs
        print("CODECS " + json.dumps({c: v[0] for c, v in codecs.items()}), flush=True)
    elif fmt == "Z256k":
        _make_formats().write_spec(src, path, shortlist["Z256k"]["spec"])
    elif fmt == "T256k":
        pq.write_table(src, str(path), row_group_size=RG, **fork_options(src, json.loads(codec_json)))
    elif fmt == "TS256k":
        mf = _make_formats()
        groups = mf.g_snapped(mf.ticker_runs(src)[1], ts_target)
        with pq.ParquetWriter(str(path), src.schema, **fork_options(src, json.loads(codec_json))) as w:
            for off, n in groups:
                w.write_table(src.slice(off, n), row_group_size=n)
    else:
        raise ValueError(fmt)
    print(f"WROTE {fmt} rows={src.num_rows} size={path.stat().st_size} write_s={time.perf_counter() - t0:.1f}", flush=True)
    print("PEAK_RSS_KIB", resource.getrusage(resource.RUSAGE_SELF).ru_maxrss, flush=True)


def slice_memory_current() -> int:
    out = subprocess.run(["systemctl", "show", f"user-{os.getuid()}.slice", "-p", "MemoryCurrent", "--value"],
                         capture_output=True, text=True, check=True).stdout.strip()
    return int(out)


def cap_bytes(cap: str) -> int:
    units = {"K": 1 << 10, "M": 1 << 20, "G": 1 << 30, "T": 1 << 40}
    return int(float(cap[:-1]) * units[cap[-1]]) if cap[-1] in units else int(cap)


def run_child(fmt: str, args, codec_map: dict | None) -> str:
    argv = [FORMATS[fmt], "-u", str(Path(__file__).resolve()), "--child", fmt, "--day", args.day,
            "--rows", str(args.rows), "--out", str(args.out), "--codecs", json.dumps(codec_map or {}),
            "--ts-target", str(args.ts_target)]
    if args.membound != "none":
        cur = slice_memory_current()
        if cur + cap_bytes(args.membound) > SLICE_LIMIT_GIB << 30:
            print(f"STOP {args.day} {fmt}: MemoryCurrent {cur / (1 << 30):.1f} GiB + cap {args.membound} "
                  f"> {SLICE_LIMIT_GIB} GiB", flush=True)
            sys.exit(4)
        argv = ["membound", args.membound] + argv
    t0 = time.perf_counter()
    p = subprocess.run(argv, capture_output=True, text=True)
    for line in p.stdout.splitlines():
        print(f"  [{fmt}] {line}", flush=True)
    if p.returncode != 0:
        print(f"CHILD FAILED {args.day} {fmt} rc={p.returncode} after {time.perf_counter() - t0:.0f}s"
              f"{' (over the membound cap)' if p.returncode == 137 else ''}\n{p.stderr[-4000:]}", flush=True)
        sys.exit(1)
    return p.stdout


def main(args) -> int:
    args.out.mkdir(parents=True, exist_ok=True)
    codec_map = None
    for fmt in FORMATS:
        stdout = run_child(fmt, args, codec_map)
        if fmt == "T256k_rs":
            codec_map = json.loads(next(ln for ln in stdout.splitlines() if ln.startswith("CODECS "))[7:])
    paths = {f: args.out / f"{args.day}.{f}.parquet" for f in FORMATS}
    sizes = {f: p.stat().st_size for f, p in paths.items()}
    for f, n in sizes.items():
        print(f"SIZE {args.day} {f} {n}", flush=True)
    print(f"CODEC_MAP {args.day} " + json.dumps(codec_map), flush=True)
    ratio = sizes["T256k"] / sizes["T256k_rs"]
    ok = sizes["T256k"] <= PARITY_LIMIT * sizes["T256k_rs"]
    print(f"PARITY {args.day} ratio={ratio:.6f} {'PASS' if ok else 'FAIL'} T256k={sizes['T256k']} "
          f"T256k_rs={sizes['T256k_rs']}", flush=True)
    rc = 0
    if not ok:
        col_bytes = _make_formats().col_bytes
        a, b = col_bytes(paths["T256k"]), col_bytes(paths["T256k_rs"])
        for c in a:
            print(f"COL_BYTES {args.day} {c} T256k={a[c]} T256k_rs={b[c]} ratio={a[c] / b[c]:.4f}", flush=True)
        rc = 3
    elif not args.keep_rs:
        paths["T256k_rs"].unlink()
    print("PEAK_RSS_KIB", resource.getrusage(resource.RUSAGE_SELF).ru_maxrss, flush=True)
    return rc


def parse(argv):
    from common import DATA

    ap = argparse.ArgumentParser()
    ap.add_argument("--day", required=True)
    ap.add_argument("--rows", type=int, default=0, help="the first N rows of E (0: all)")
    ap.add_argument("--out", type=Path, default=DATA / "readset")
    ap.add_argument("--membound", default="48G", help="cap of each child, or none")
    ap.add_argument("--keep-rs", action="store_true", help="keep T256k_rs after a PASS")
    ap.add_argument("--ts-target", type=int, default=RG, help="TS256k's row-group target (g_snapped)")
    ap.add_argument("--child", choices=list(FORMATS))
    ap.add_argument("--codecs", default="{}")
    return ap.parse_args(argv)


if __name__ == "__main__":
    a = parse(sys.argv[1:])
    if a.child:
        child_main(a.child, a.day, a.rows, a.out, a.codecs, a.ts_target)
    else:
        sys.exit(main(a))
