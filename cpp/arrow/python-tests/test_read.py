"""pyarrow built on the Arrow C++ fork reads every PCODEC conformance vector: the C++ reader
finds the codec, so reading needs no change to pyarrow's Cython."""

from __future__ import annotations

from typing import Any

import pyarrow.parquet as pq
import pytest

from conftest import TESTDATA, canonical, pcodec_files

FILES = pcodec_files()


def test_the_vectors_hold_pcodec_files() -> None:
    assert len(FILES) >= 20
    assert "standard_control" not in {f["name"] for f in FILES}


@pytest.mark.parametrize("entry", FILES, ids=[f["name"] for f in FILES])
def test_file_reads_to_the_expected_rows(entry: dict[str, Any]) -> None:
    expected = (TESTDATA / entry["expected"]).read_bytes()
    table = pq.read_table(TESTDATA / entry["file"])
    assert canonical.dumps(table).encode() == expected


@pytest.mark.parametrize("entry", [f for f in FILES if f["row_groups"] > 0], ids=lambda f: f["name"])
def test_column_compression_of_a_pcodec_file_is_pcodec(entry: dict[str, Any]) -> None:
    meta = pq.ParquetFile(TESTDATA / entry["file"]).metadata
    row_group = meta.row_group(0)
    names = [row_group.column(i).compression for i in range(row_group.num_columns)]
    # FORK.patch maps the codec in pyarrow's Cython (compression_name_from_enum)
    assert "PCODEC" in names
    assert "UNKNOWN" not in names
