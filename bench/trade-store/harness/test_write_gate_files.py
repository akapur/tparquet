"""Task 3 of docs/plans/2026-11-22-P2-trade-store-gate.md, on the first 200,000 rows of DATA/2018-06-13.E.arrow
(first rows, so whole ticker runs): write_gate_files.py --rows 200000 --out tmp_path --ts-target 20000 writes the
four files of D4, and
- T256k has PCODEC on exactly the columns T256k_rs has it on, no dictionary on those columns, V2 data pages, one
  262,144-row group at this size, and a page index;
- TS256k's row groups end on ticker boundaries: --ts-target 20000, which the parent forwards to the TS256k child,
  gives many groups on the slice (262,144 would give one), each ending on a ticker-run boundary, sizes
  g_snapped(ticker_runs(slice), 20000);
- the script prints a PARITY line with both sizes.
Footer facts come from the forked pyarrow, so the test runs in PY_FORK: run as a script by another interpreter
(make -C bench/trade-store harness-test runs it with PY_STOCK), it re-executes itself with PY_FORK. The children run
without membound (--membound none): make harness-test's membound bounds them, and nesting is forbidden.
test_ts_target_default checks, without a run, that --ts-target defaults to the rg of shortlist.json's T256k spec."""

import json, os, re, subprocess, sys, tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PY_FORK = os.environ.get("PY_FORK", str(ROOT / "target/cpp/venv-fork-cp314/bin/python"))
DAY = "2018-06-13"
ROWS = 200_000
FORMATS = ("Z256k", "T256k_rs", "T256k", "TS256k")
TS_TARGET = 20_000

if __name__ == "__main__":
    import pyarrow

    if "+tparquet" not in pyarrow.__version__:
        os.execv(PY_FORK, [PY_FORK, "-u", __file__])

import pyarrow.parquet as pq

sys.path.insert(0, str(HERE))


def first_page_type(path: Path, offset: int) -> int:
    """PageType of the page header at offset: compact Thrift, field 1 (type, i32) comes first."""
    with path.open("rb") as f:
        f.seek(offset)
        head = f.read(2)
    assert head[0] == 0x15, f"page header at {offset} does not start with field 1 i32: {head!r}"
    return head[1] >> 1  # zigzag varint of a small non-negative value


def codecs(md) -> dict[str, str]:
    out: dict[str, set] = {}
    for rg in range(md.num_row_groups):
        for i in range(md.num_columns):
            c = md.row_group(rg).column(i)
            out.setdefault(c.path_in_schema, set()).add(c.compression)
    assert all(len(v) == 1 for v in out.values()), out
    return {k: v.pop() for k, v in out.items()}


def test_ts_target_default() -> None:
    """TS256k's default row-group target is the T256k spec's rg (D4: g_snapped(ticker_runs(R), 262144)).
    test_write_gate_files passes --ts-target, so it sees neither a changed default nor drift from shortlist.json."""
    from write_gate_files import parse

    rg = json.loads((HERE / "shortlist.json").read_text())["T256k"]["spec"]["rg"]
    got = parse(["--day", DAY]).ts_target
    assert got == rg, f"--ts-target defaults to {got}, the rg of shortlist.json's T256k spec is {rg}"
    print(f"--ts-target defaults to {got:,}, the rg of shortlist.json's T256k spec, OK")


def test_write_gate_files(tmp_path: Path) -> None:
    p = subprocess.run([sys.executable, "-u", str(HERE / "write_gate_files.py"), "--day", DAY, "--rows", str(ROWS),
                        "--out", str(tmp_path), "--membound", "none", "--keep-rs", "--ts-target", str(TS_TARGET)],
                       capture_output=True, text=True)
    assert p.returncode == 0, f"rc={p.returncode}\n{p.stdout}\n{p.stderr}"
    files = {f: tmp_path / f"{DAY}.{f}.parquet" for f in FORMATS}
    for f, path in files.items():
        assert path.exists(), f"{f} missing\n{p.stdout}"

    rs = codecs(pq.ParquetFile(files["T256k_rs"]).metadata)
    pcodec_cols = {c for c, v in rs.items() if v == "PCODEC"}
    assert pcodec_cols and pcodec_cols != set(rs), rs  # the auto policy picks PCODEC on some columns, not all
    for name in ("T256k", "TS256k"):
        md = pq.ParquetFile(files[name]).metadata
        got = codecs(md)
        assert {c for c, v in got.items() if v == "PCODEC"} == pcodec_cols, (name, got, rs)
        assert all(v == "ZSTD" for c, v in got.items() if c not in pcodec_cols), (name, got)
        for rg in range(md.num_row_groups):
            for i in range(md.num_columns):
                c = md.row_group(rg).column(i)
                assert c.has_offset_index and c.has_column_index, (name, c.path_in_schema, "page index")
                assert c.is_stats_set, (name, c.path_in_schema, "statistics")
                if c.path_in_schema in pcodec_cols:
                    assert not c.has_dictionary_page and "RLE_DICTIONARY" not in c.encodings, (name, c.path_in_schema)
                assert first_page_type(files[name], c.data_page_offset) == 3, (name, c.path_in_schema, "V2 page")

    md = pq.ParquetFile(files["T256k"]).metadata
    assert md.num_rows == ROWS and md.num_row_groups == 1, (md.num_rows, md.num_row_groups)
    z = pq.ParquetFile(files["Z256k"]).metadata
    assert z.num_rows == ROWS and z.num_row_groups == 1, (z.num_rows, z.num_row_groups)
    assert set(codecs(z).values()) == {"ZSTD"}, codecs(z)

    from common import load_source
    from write_gate_files import _make_formats

    ts = pq.ParquetFile(files["TS256k"])
    groups = [ts.metadata.row_group(rg).num_rows for rg in range(ts.metadata.num_row_groups)]
    assert len(groups) > 1, f"TS256k has {groups}: --ts-target {TS_TARGET} did not reach the TS256k child"
    tickers = ts.read(columns=["ticker"])["ticker"].to_pylist()
    assert len(tickers) == ROWS, len(tickers)
    ends, end = [], 0
    for n in groups:
        end += n
        ends.append(end)
    assert ends[-1] == ROWS, ends
    for e in ends[:-1]:
        assert tickers[e - 1] != tickers[e], f"TS256k row group ends inside the run of {tickers[e]} at row {e}"
    mf = _make_formats()
    want = [n for _, n in mf.g_snapped(mf.ticker_runs(load_source(DAY).slice(0, ROWS))[1], TS_TARGET)]
    assert groups == want, (groups, want)

    sizes = {f: path.stat().st_size for f, path in files.items()}
    m = re.search(rf"^PARITY {DAY} ratio=(\S+) (PASS|FAIL) T256k=(\d+) T256k_rs=(\d+)$", p.stdout, re.M)
    assert m, p.stdout
    assert int(m[3]) == sizes["T256k"] and int(m[4]) == sizes["T256k_rs"], (m.groups(), sizes)
    assert abs(float(m[1]) - sizes["T256k"] / sizes["T256k_rs"]) < 1e-4, (m[1], sizes)
    assert m[2] == ("PASS" if sizes["T256k"] <= 1.01 * sizes["T256k_rs"] else "FAIL"), (m.groups(), sizes)
    assert p.stdout.rstrip().splitlines()[-1].startswith("PEAK_RSS_KIB "), p.stdout
    print(f"gate files on {ROWS:,} rows: {sizes}, PCODEC on {sorted(pcodec_cols)}, "
          f"{len(groups)} TS256k groups (--ts-target {TS_TARGET:,}) on ticker boundaries, {m[0]} OK")


if __name__ == "__main__":
    test_ts_target_default()
    with tempfile.TemporaryDirectory() as d:
        test_write_gate_files(Path(d))
