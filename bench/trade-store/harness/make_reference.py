"""The reference table R and the encoded table E of one day (D3, D3a of
docs/plans/2026-11-22-P2-trade-store-gate.md).

    make_reference.py DAY [--csv PATH] [--out PATH] [--out-e PATH]

Reads MASSIVE/<DAY>.csv.gz with the ETL snapshot's read_source_csv, transforms it with transform_day, and writes
DATA/<DAY>.R.arrow, uncompressed Arrow IPC: ETL's output with SCHEMA (every column not null, ticker as string, the
timestamps timestamp[ns, tz=UTC]). Then writes DATA/<DAY>.E.arrow = encode_offsets(R) (common.py), uncompressed
IPC with E_SCHEMA: participant_timestamp and trf_timestamp as int64 sip_timestamp - v, lossless. A different
schema, a null, or a ticker whose rows are not contiguous exits non-zero (stop and report). Prints the row counts,
the CSV's data-line count, and PEAK_RSS_KIB last. Run with the stock venv (PY_STOCK)."""

import argparse, datetime, gzip, os, resource, sys, time
from pathlib import Path

import pyarrow as pa
import pyarrow.compute as pc

B = Path(__file__).resolve().parent
sys.path.insert(0, str(B.parent))  # bench/trade-store: the etl_snapshot package
sys.path.insert(0, str(B))
from common import DATA, OFFSET_COLS, encode_offsets

MASSIVE = Path(os.environ.get("MASSIVE", str(Path.home() / "Development/ETL/tmp/massive/trades_v1")))

_TS = pa.timestamp("ns", tz="UTC")
_U8 = ["exchange", "trf", "tape", "correction", "condition_settlement", "condition_tte_reason",
       "condition_hours_or_sold", "condition_trade_detail"]
SCHEMA = pa.schema(
    [pa.field("ticker", pa.string(), nullable=False),
     pa.field("sip_timestamp", _TS, nullable=False),
     pa.field("sequence_number", pa.int64(), nullable=False),
     pa.field("participant_timestamp", _TS, nullable=False),
     pa.field("trf_timestamp", _TS, nullable=False),
     pa.field("price_e6", pa.int64(), nullable=False),
     pa.field("size_e6", pa.int64(), nullable=False)]
    + [pa.field(c, pa.uint8(), nullable=False) for c in _U8]
    + [pa.field("trade_through_exempt_flag", pa.bool_(), nullable=False)]
    + [pa.field(f"unparsed_{i}", pa.uint8(), nullable=False) for i in range(1, 5)]
)
E_SCHEMA = pa.schema([pa.field(f.name, pa.int64(), nullable=False) if f.name in OFFSET_COLS else f for f in SCHEMA])
_TICKER_TYPES = (pa.string(), pa.large_string(), pa.string_view())


def csv_data_lines(path: Path) -> int:
    n = 0
    with gzip.open(path, "rb") as f:
        while chunk := f.read(64 << 20):
            n += chunk.count(b"\n")
    return n - 1  # the header


def assert_ticker_runs_contiguous(ticker: pa.ChunkedArray) -> int:
    """Each ticker's rows form one run. Returns the number of runs."""
    a = ticker.combine_chunks()
    n = len(a)
    if n == 0:
        return 0
    changes = pc.indices_nonzero(pc.not_equal(a.slice(1), a.slice(0, n - 1)))
    starts = pa.concat_arrays([pa.array([0], pa.uint64()), pc.add(changes, pa.scalar(1, pa.uint64()))])
    names = pc.take(a, starts)
    distinct = pc.count_distinct(names).as_py()
    assert distinct == len(names), f"ticker runs are not contiguous: {len(names):,} runs of {distinct:,} tickers"
    return len(names)


def to_reference(t: pa.Table) -> pa.Table:
    """The transform's Arrow table as SCHEMA; exits on any other names, types or a null."""
    got = [(f.name, f.type) for f in t.schema]
    want = [(f.name, f.type) for f in SCHEMA]
    ok = len(got) == len(want) and got[0][0] == "ticker" and got[0][1] in _TICKER_TYPES and got[1:] == want[1:]
    if not ok:
        sys.exit(f"STOP: schema differs from D3\n--- got\n{t.schema}\n--- want\n{SCHEMA}")
    nulls = {c: t[c].null_count for c in t.column_names if t[c].null_count}
    if nulls:
        sys.exit(f"STOP: nulls in {nulls}")
    cols = [t["ticker"].cast(pa.string())] + [t[c] for c in t.column_names[1:]]
    return pa.Table.from_arrays(cols, schema=SCHEMA)


def write_ipc(t: pa.Table, out: Path) -> None:
    """Uncompressed Arrow IPC file, written to a temporary name and renamed."""
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_name(out.name + ".tmp")
    with pa.ipc.new_file(str(tmp), t.schema) as w:
        w.write_table(t)
    os.replace(tmp, out)
    print(f"wrote {out} {out.stat().st_size:,} bytes", flush=True)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("day")
    ap.add_argument("--csv", type=Path, help="default MASSIVE/<day>.csv.gz")
    ap.add_argument("--out", type=Path, help="default DATA/<day>.R.arrow")
    ap.add_argument("--out-e", type=Path, help="default DATA/<day>.E.arrow")
    a = ap.parse_args()
    csv = a.csv or MASSIVE / f"{a.day}.csv.gz"
    out = a.out or DATA / f"{a.day}.R.arrow"
    out_e = a.out_e or DATA / f"{a.day}.E.arrow"

    from etl_snapshot.trades.transform import read_source_csv, transform_day

    t0 = time.perf_counter()
    frame = transform_day(read_source_csv(csv), datetime.date.fromisoformat(a.day))
    print(f"transform {time.perf_counter() - t0:.1f}s", flush=True)
    r = to_reference(frame.to_arrow())
    del frame
    runs = assert_ticker_runs_contiguous(r["ticker"])
    write_ipc(r, out)
    print(f"rows {r.num_rows:,}", flush=True)
    print(f"ticker_runs {runs:,}", flush=True)
    e = encode_offsets(r)
    del r
    if not e.schema.equals(E_SCHEMA):
        sys.exit(f"STOP: E schema differs from D3a\n--- got\n{e.schema}\n--- want\n{E_SCHEMA}")
    write_ipc(e, out_e)
    print(f"rows_e {e.num_rows:,}", flush=True)
    del e
    print(f"csv_data_lines {csv_data_lines(csv):,}", flush=True)
    print(f"PEAK_RSS_KIB {resource.getrusage(resource.RUSAGE_SELF).ru_maxrss}", flush=True)


if __name__ == "__main__":
    main()
