import json
import os
from pathlib import Path

import pyarrow as pa
import pyarrow.compute as pc

# DATA: generated files (sources, read set, results, logs), never in the repo (D1).
DATA = Path(os.environ.get("DATA", str(Path.home() / "tmp/tparq-bench/gate")))
B = Path(__file__).resolve().parent

COLS3 = ["sip_timestamp", "price_e6", "size_e6"]


# D3a of docs/plans/2026-11-22-P2-trade-store-gate.md: the encoded table E stores these columns as int64
# sip_timestamp - v, with no special case (ETL's absent value 0 becomes sip). decode_offsets inverts it exactly.
OFFSET_COLS = ["participant_timestamp", "trf_timestamp"]
_TS = pa.timestamp("ns", tz="UTC")


def encode_offsets(t: pa.Table) -> pa.Table:
    """E from R: each OFFSET_COLS column v becomes int64 not null sip_timestamp - v (lossless)."""
    sip = t["sip_timestamp"].cast(pa.int64())
    for c in OFFSET_COLS:
        off = pc.subtract_checked(sip, t[c].cast(pa.int64()))
        t = t.set_column(t.schema.get_field_index(c), pa.field(c, pa.int64(), nullable=False), off)
    return t


def decode_offsets(t: pa.Table) -> pa.Table:
    """R from E: v = sip_timestamp - offset, as timestamp[ns, tz=UTC] not null."""
    sip = t["sip_timestamp"].cast(pa.int64())
    for c in OFFSET_COLS:
        v = pc.subtract_checked(sip, t[c]).cast(_TS)
        t = t.set_column(t.schema.get_field_index(c), pa.field(c, _TS, nullable=False), v)
    return t


def load_source(day: str) -> pa.Table:
    """E of the day (DATA/<day>.E.arrow, written by make_reference.py), memory-mapped, as is."""
    return pa.ipc.open_file(pa.memory_map(str(DATA / f"{day}.E.arrow"))).read_all()


class WholeFile:
    """File-like whose read() returns the original bytes object, not a copy (unlike io.BytesIO)."""

    def __init__(self, data: bytes):
        self.data = data

    def read(self, *args) -> bytes:
        return self.data


def tickers(day: str) -> list[str]:
    return json.loads((B / f"tickers_{day}.json").read_text())


def assert_same(a: pa.Table, b: pa.Table) -> None:
    assert a.column_names == b.column_names, (a.column_names, b.column_names)
    if not a.schema.equals(b.schema, check_metadata=False):
        print(f"schema differs; casting\n--- a\n{a.schema}\n--- b\n{b.schema}", flush=True)
        a = a.cast(b.schema)
    for i, name in enumerate(a.column_names):
        assert a.column(i).equals(b.column(i)), f"column {name} differs"
