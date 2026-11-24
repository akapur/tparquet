import json
import os
from pathlib import Path

import pyarrow as pa
import pyarrow.compute as pc

# DATA: generated files (sources, read set, results, logs), never in the repo (D1).
DATA = Path(os.environ.get("DATA", str(Path.home() / "tmp/tparq-bench/gate")))
B = Path(__file__).resolve().parent

COLS3 = ["sip_timestamp", "price_e6", "size_e6"]


def with_offsets(t):
    sip = t["sip_timestamp"].cast(pa.int64())
    out = t
    for c in ["participant_timestamp", "trf_timestamp"]:
        v = t[c].cast(pa.int64())
        off = pc.if_else(pc.equal(v, 0), 0, pc.subtract(sip, v))
        out = out.set_column(out.schema.get_field_index(c), pa.field(c, pa.int64(), nullable=False), off)
    return out


def load_source(day: str) -> pa.Table:
    return with_offsets(pa.ipc.open_file(pa.memory_map(str(DATA / f"{day}.arrow"))).read_all())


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
