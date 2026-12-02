"""pyarrow built on the Arrow C++ fork writes PCODEC: the FORK.patch changes to pyarrow's Cython
(`libparquet.pxd`, `libarrow.pxd`, `_parquet.pyx`, `io.pxi`) map the name "pcodec" to the codec."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

ROWS = 100_000


def table() -> pa.Table:
    rng = np.random.default_rng(20261124)
    ts = rng.integers(1_700_000_000_000_000_000, 1_800_000_000_000_000_000, ROWS)
    words = np.array(["AAPL", "MSFT", "GOOG", "AMZN", "NVDA", "TSLA", "META"])
    return pa.table(
        {
            "a": pa.array(rng.integers(-(2**40), 2**40, ROWS), pa.int64()),
            "d": pa.array(rng.normal(100.0, 15.0, ROWS), pa.float64()),
            "ts": pa.array(ts, pa.timestamp("ns", tz="UTC")),
            "s": pa.array(words[rng.integers(0, len(words), ROWS)], pa.string()),
        }
    )


def test_pcodec_per_column_round_trips(tmp_path: Path) -> None:
    t = table()
    f = tmp_path / "t.parquet"
    pq.write_table(
        t, f, compression={"a": "pcodec", "s": "zstd"}, use_dictionary=["s"], data_page_version="2.0"
    )
    assert pq.read_table(f).equals(t)
    meta = pq.ParquetFile(f).metadata
    assert meta.row_group(0).column(0).compression == "PCODEC"
    assert meta.row_group(0).column(3).compression == "ZSTD"
    assert meta.metadata[b"parquet.pcodec.version"] == b"1"


def test_pcodec_on_every_column_round_trips(tmp_path: Path) -> None:
    t = table()
    f = tmp_path / "t.parquet"
    pq.write_table(t, f, compression="pcodec")
    assert pq.read_table(f).equals(t)
    row_group = pq.ParquetFile(f).metadata.row_group(0)
    assert [row_group.column(i).compression for i in range(4)] == ["PCODEC"] * 4


def test_pcodec_level_12_round_trips(tmp_path: Path) -> None:
    t = table()
    f = tmp_path / "t.parquet"
    pq.write_table(t, f, compression={"a": "pcodec"}, compression_level={"a": 12})
    assert pq.read_table(f).equals(t)
    assert pq.ParquetFile(f).metadata.row_group(0).column(0).compression == "PCODEC"


def test_pcodec_level_13_is_refused(tmp_path: Path) -> None:
    with pytest.raises(pa.ArrowInvalid):
        pq.write_table(
            table(), tmp_path / "t.parquet", compression={"a": "pcodec"}, compression_level={"a": 13}
        )


def test_pcodec_is_an_arrow_codec() -> None:
    assert pa.Codec.is_available("pcodec")
    assert pa.Codec("pcodec").name == "pcodec"


def test_an_unknown_codec_name_is_still_refused(tmp_path: Path) -> None:
    with pytest.raises(pa.ArrowException):
        pq.write_table(table(), tmp_path / "t.parquet", compression="nope")
