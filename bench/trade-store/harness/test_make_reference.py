"""Task 2 of docs/plans/2026-11-22-P2-trade-store-gate.md, on the first 50,000 data lines of the 2018-06-13
Massive CSV (header kept, gzip'd to a temporary directory):
1. the snapshot's transform_day(read_source_csv(...)) equals ETL's own output, produced by ETL's venv
   (read-only use, saved as IPC; no membound of its own: make harness-test's membound bounds it, and nesting is
   forbidden);
2. make_reference.py on the slice writes R with the D3 schema, the slice's row count and contiguous ticker runs,
   and E with the D3a schema, which decodes to R;
3. decode_offsets(encode_offsets(R)) == R, an absent (0) timestamp and v == sip included (D3a).
Runs as a script (make -C bench/trade-store harness-test) or under pytest (tmp_path)."""

import datetime, gzip, os, subprocess, sys, tempfile
from pathlib import Path

import pyarrow as pa

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))  # bench/trade-store: the etl_snapshot package
sys.path.insert(0, str(HERE))

MASSIVE = Path(os.environ.get("MASSIVE", str(Path.home() / "Development/ETL/tmp/massive/trades_v1")))
ETL_PY = Path(os.environ.get("ETL_PY", str(Path.home() / "Development/ETL/.venv/bin/python")))
DAY = "2018-06-13"
LINES = 50_000

ETL_CHILD = """import datetime, sys
import pyarrow as pa
from massiveetl.equities.us.trades.transform import read_source_csv, transform_day
t = transform_day(read_source_csv(sys.argv[1]), datetime.date.fromisoformat(sys.argv[2])).to_arrow()
with pa.ipc.new_file(sys.argv[3], t.schema) as w:
    w.write_table(t)
"""


def write_slice(tmp: Path) -> Path:
    """The first LINES data lines of the day's CSV, header kept, gzip'd."""
    out = tmp / f"{DAY}.csv.gz"
    with gzip.open(MASSIVE / f"{DAY}.csv.gz", "rb") as src, gzip.open(out, "wb", compresslevel=1) as dst:
        for _ in range(LINES + 1):
            dst.write(src.readline())
    return out


def read_ipc(path: Path) -> pa.Table:
    with pa.ipc.open_file(str(path)) as r:
        return r.read_all()


def test_snapshot_matches_etl(tmp_path: Path) -> None:
    from etl_snapshot.trades.transform import read_source_csv, transform_day

    csv = write_slice(tmp_path)
    etl_out = tmp_path / "etl.arrow"
    subprocess.run([str(ETL_PY), "-u", "-c", ETL_CHILD, str(csv), DAY, str(etl_out)], check=True, cwd=tmp_path)
    ours = transform_day(read_source_csv(csv), datetime.date.fromisoformat(DAY)).to_arrow()
    theirs = read_ipc(etl_out)
    assert ours.num_rows == theirs.num_rows > 0, (ours.num_rows, theirs.num_rows)
    assert ours.equals(theirs), f"snapshot differs from ETL\n--- ours\n{ours.schema}\n--- ETL\n{theirs.schema}"
    print(f"snapshot equals ETL on {ours.num_rows:,} rows OK")


def test_make_reference(tmp_path: Path) -> None:
    import make_reference as mr

    csv = write_slice(tmp_path)
    out = tmp_path / "R.arrow"
    out_e = tmp_path / "E.arrow"
    p = subprocess.run([sys.executable, "-u", str(HERE / "make_reference.py"), DAY, "--csv", str(csv),
                        "--out", str(out), "--out-e", str(out_e)], check=True, capture_output=True, text=True)
    t = read_ipc(out)
    assert t.schema.equals(mr.SCHEMA), f"schema\n{t.schema}"
    for c in ("participant_timestamp", "trf_timestamp"):
        assert t.schema.field(c).type == pa.timestamp("ns", tz="UTC"), t.schema  # R is ETL's output as is
    assert all(not f.nullable for f in t.schema), t.schema
    assert [f.name for f in t.schema][:3] == ["ticker", "sip_timestamp", "sequence_number"]
    assert t.schema.field("ticker").type == pa.string()
    assert t.schema.field("sip_timestamp").type == pa.timestamp("ns", tz="UTC")
    assert t.num_rows == LINES, t.num_rows  # the transform drops no row of this slice
    assert f"rows {LINES:,}" in p.stdout and f"csv_data_lines {LINES:,}" in p.stdout, p.stdout
    assert p.stdout.rstrip().splitlines()[-1].startswith("PEAK_RSS_KIB "), p.stdout
    runs = t["ticker"].combine_chunks()
    starts = [i for i in range(len(runs)) if i == 0 or runs[i] != runs[i - 1]]
    names = [runs[i].as_py() for i in starts]
    assert len(names) == len(set(names)) > 1, "ticker runs are contiguous"
    # the contiguity check itself rejects interleaved tickers
    try:
        mr.assert_ticker_runs_contiguous(pa.chunked_array([pa.array(["A", "B", "A"])]))
    except AssertionError:
        pass
    else:
        raise AssertionError("A, B, A passed the contiguity check")
    from common import decode_offsets

    e = read_ipc(out_e)
    assert e.schema.equals(mr.E_SCHEMA), f"E schema\n{e.schema}"
    for c in ("participant_timestamp", "trf_timestamp"):
        assert e.schema.field(c).type == pa.int64() and not e.schema.field(c).nullable, e.schema
    assert e.num_rows == t.num_rows, (e.num_rows, t.num_rows)
    assert f"rows_e {LINES:,}" in p.stdout, p.stdout
    assert decode_offsets(e).equals(t), "E does not decode to R"
    print(f"make_reference on {t.num_rows:,} rows, {len(names)} tickers, E decodes to R OK")


def test_offsets_round_trip(tmp_path: Path) -> None:
    from common import decode_offsets, encode_offsets
    from etl_snapshot.trades.transform import read_source_csv, transform_day
    import make_reference as mr

    r = mr.to_reference(transform_day(read_source_csv(write_slice(tmp_path)),
                                      datetime.date.fromisoformat(DAY)).to_arrow())
    zeros = r["trf_timestamp"].cast(pa.int64()).to_numpy() == 0
    assert zeros.any() and not zeros.all(), "the slice has absent and present trf_timestamp"
    e = encode_offsets(r)
    assert e.schema.equals(mr.E_SCHEMA), e.schema
    assert decode_offsets(e).equals(r), "slice round trip"
    # no special case: absent (0) becomes sip, v == sip becomes 0, and both decode back
    ts = pa.timestamp("ns", tz="UTC")
    sip = [1_528_900_000_000_000_000, 5, 7]
    small = pa.table({"sip_timestamp": pa.array(sip, ts), "participant_timestamp": pa.array([0, 5, 9], ts),
                      "trf_timestamp": pa.array([sip[0], 0, 0], ts)})
    small = small.cast(pa.schema([pa.field(f.name, f.type, nullable=False) for f in small.schema]))
    enc = encode_offsets(small)
    assert enc["participant_timestamp"].to_pylist() == [sip[0], 0, -2], enc
    assert enc["trf_timestamp"].to_pylist() == [0, 5, 7], enc
    assert decode_offsets(enc).equals(small), decode_offsets(enc)
    print(f"offsets round trip on {r.num_rows:,} rows ({int(zeros.sum()):,} absent trf) OK")


if __name__ == "__main__":
    for test in (test_snapshot_matches_etl, test_make_reference, test_offsets_round_trip):
        with tempfile.TemporaryDirectory() as d:
            test(Path(d))
