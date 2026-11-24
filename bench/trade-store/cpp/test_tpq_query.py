"""tpq_query, the C++ query tool over arrow::dataset, against forked pyarrow: on a table shaped
like the trade store, written as PCODEC Parquet and as an Arrow IPC oracle, every query returns
the row count pyarrow gets, equals the oracle, names the column and row of a corrupted oracle,
exits 1 on an Arrow error and 2 on a usage error. The binary is $TPQ_QUERY (make -C cpp
tpq-query-test sets it)."""

from __future__ import annotations

import json
import os
import subprocess
from typing import TYPE_CHECKING

import numpy as np
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq
import pytest

if TYPE_CHECKING:
    from pathlib import Path

ROWS = 300_000
TICKERS = [f"T{i:02d}" for i in range(30)]
ONE = "T07"
TEN = TICKERS[:10]  # holds ONE, so the corrupted row is in every query's result
INT64 = ["price_e6", "size_e6", "sequence_number"]

# (id, tpq_query arguments, pq.read_table columns, pq.read_table filters)
CASES = [
    ("all", [], None, None),
    (
        "columns",
        ["--columns", "sip_timestamp,price_e6,size_e6"],
        ["sip_timestamp", "price_e6", "size_e6"],
        None,
    ),
    ("one-ticker", ["--ticker", ONE], None, [("ticker", "=", ONE)]),
    (
        "ten-tickers",
        [a for t in TEN for a in ("--ticker", t)],
        None,
        [("ticker", "in", TEN)],
    ),
    ("no-pre-buffer", ["--pre-buffer", "off"], None, None),
    (
        "coalesce",
        ["--hole-size-limit", "4194304", "--range-size-limit", "67108864"],
        None,
        None,
    ),
    ("from-memory", ["--from-memory"], None, None),
]
IDS = [c[0] for c in CASES]


def _binary() -> str:
    binary = os.environ.get("TPQ_QUERY")
    if not binary:
        pytest.fail("TPQ_QUERY is not set (run make -C cpp tpq-query-test)")
    return binary


def _table() -> pa.Table:
    rng = np.random.default_rng(7)
    ticker = np.sort(rng.choice(np.array(TICKERS), ROWS))
    start = np.datetime64("2026-11-02T14:30:00", "ns").astype(np.int64)
    ts = start + np.cumsum(rng.integers(0, 2_000_000, ROWS))
    return pa.table(
        {
            "ticker": pa.array(ticker, pa.string()),
            "sip_timestamp": pa.array(ts, pa.timestamp("ns", tz="UTC")),
            "price_e6": pa.array(rng.integers(1_000_000, 500_000_000, ROWS), pa.int64()),
            "size_e6": pa.array(rng.integers(1, 10_000, ROWS) * 1_000_000, pa.int64()),
            "sequence_number": pa.array(np.arange(ROWS) * 3 + 11, pa.int64()),
            "exchange": pa.array(rng.integers(1, 20, ROWS), pa.uint8()),
        }
    )


def _write_ipc(table: pa.Table, path: Path) -> None:
    with pa.OSFile(str(path), "wb") as sink, pa.ipc.new_file(sink, table.schema) as writer:
        writer.write_table(table)


@pytest.fixture(scope="module")
def table() -> pa.Table:
    return _table()


@pytest.fixture(scope="module")
def corrupted_row(table: pa.Table) -> int:
    """The row of the table whose price_e6 the corrupted oracle changes: one of ticker ONE."""
    return int(pc.index(table["ticker"], ONE).as_py()) + 5


@pytest.fixture(scope="module")
def files(tmp_path_factory: pytest.TempPathFactory, table: pa.Table, corrupted_row: int) -> dict[str, Path]:
    d = tmp_path_factory.mktemp("trades")
    parquet = d / "trades.parquet"
    pq.write_table(
        table,
        parquet,
        compression={c: ("PCODEC" if c in INT64 else "SNAPPY") for c in table.column_names},
        row_group_size=65_536,
    )
    oracle = d / "trades.arrow"
    _write_ipc(table, oracle)
    prices = table["price_e6"].to_numpy().copy()
    prices[corrupted_row] += 1
    corrupt = table.set_column(table.schema.get_field_index("price_e6"), "price_e6", pa.array(prices, pa.int64()))
    corrupted = d / "corrupted.arrow"
    _write_ipc(corrupt, corrupted)
    return {"parquet": parquet, "oracle": oracle, "corrupted": corrupted}


def _run(args: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run([_binary(), *args], capture_output=True, text=True, check=False)


def test_parquet_columns_are_pcodec(files: dict[str, Path]) -> None:
    meta = pq.ParquetFile(files["parquet"]).metadata
    assert meta.num_row_groups == -(-ROWS // 65_536)
    rg = meta.row_group(0)
    codecs = {rg.column(i).path_in_schema: rg.column(i).compression for i in range(rg.num_columns)}
    assert all(codecs[c] == "PCODEC" for c in INT64), codecs


@pytest.mark.parametrize(("name", "args", "columns", "filters"), CASES, ids=IDS)
def test_rows_match_pyarrow(
    files: dict[str, Path], name: str, args: list[str], columns: list[str] | None, filters: object
) -> None:
    result = _run(["--file", str(files["parquet"]), *args])
    assert result.returncode == 0, result.stderr
    out = json.loads(result.stdout)
    expected = pq.read_table(files["parquet"], columns=columns, filters=filters).num_rows
    assert out["rows"] == expected
    assert 0 < expected <= ROWS
    for key in ("wall_s", "cpu_s", "read_bytes", "cpu_threads", "io_threads"):
        assert key in out, out
    assert out["cpu_threads"] == 64


@pytest.mark.parametrize(("name", "args", "columns", "filters"), CASES, ids=IDS)
def test_equals_ipc_oracle(
    files: dict[str, Path], name: str, args: list[str], columns: list[str] | None, filters: object
) -> None:
    result = _run(
        ["--file", str(files["parquet"]), *args, "--compare-to", str(files["oracle"]), "--oracle-format", "ipc"]
    )
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)["equal"] is True


@pytest.mark.parametrize(("name", "args", "columns", "filters"), CASES, ids=IDS)
def test_corrupted_oracle_names_the_column_and_row(
    files: dict[str, Path],
    corrupted_row: int,
    name: str,
    args: list[str],
    columns: list[str] | None,
    filters: object,
) -> None:
    result = _run(
        ["--file", str(files["parquet"]), *args, "--compare-to", str(files["corrupted"]), "--oracle-format", "ipc"]
    )
    assert result.returncode == 1, result.stderr
    assert result.stdout == ""
    # the corrupted row's index in this query's result: sequence_number is unique, row * 3 + 11
    seq = pq.read_table(files["parquet"], columns=["sequence_number"], filters=filters)["sequence_number"]
    row = int(np.flatnonzero(seq.to_numpy() == corrupted_row * 3 + 11)[0])
    assert result.stderr.startswith(f"mismatch: column price_e6, row {row}: "), result.stderr


@pytest.mark.parametrize(("name", "args", "columns", "filters"), CASES, ids=IDS)
def test_missing_file_is_a_usage_error(name: str, args: list[str], columns: list[str] | None, filters: object) -> None:
    assert _run(args).returncode == 2


@pytest.mark.parametrize(
    ("args", "message"),
    [
        (["--oracle-format", "ipc"], "--oracle-format needs --compare-to"),
        (["--hole-size-limit", "4194304"], "--hole-size-limit and --range-size-limit go together"),
        (["--range-size-limit", "67108864"], "--hole-size-limit and --range-size-limit go together"),
        (["--pre-buffer", "yes"], "--pre-buffer: on or off"),
        (["--no-such-flag", "1"], "unknown option: --no-such-flag"),
        (["--threads", "0"], "--threads: not an integer in [1, 2147483647]"),
        (["--threads", "2147483648"], "--threads: not an integer in [1, 2147483647]"),
        (["--threads", "4294967297"], "--threads: not an integer in [1, 2147483647]"),
        (["--threads"], "--threads: missing value"),
    ],
    ids=[
        "oracle-format-alone",
        "hole-size-limit-alone",
        "range-size-limit-alone",
        "bad-pre-buffer",
        "unknown-flag",
        "threads-zero",
        "threads-over-int",
        "threads-wraps-to-one",
        "threads-no-value",
    ],
)
def test_usage_error_exits_two(files: dict[str, Path], args: list[str], message: str) -> None:
    result = _run(["--file", str(files["parquet"]), *args])
    assert result.returncode == 2, result.stdout + result.stderr
    assert result.stdout == ""
    assert result.stderr.startswith(f"tpq_query: {message}"), result.stderr


@pytest.mark.parametrize(
    "where",
    ["file", "file-from-memory", "oracle"],
)
def test_arrow_error_exits_one(files: dict[str, Path], where: str) -> None:
    missing = files["parquet"].parent / "no-such-file.parquet"
    args = {
        "file": ["--file", str(missing)],
        "file-from-memory": ["--file", str(missing), "--from-memory"],
        "oracle": ["--file", str(files["parquet"]), "--compare-to", str(missing), "--oracle-format", "parquet"],
    }[where]
    result = _run(args)
    assert result.returncode == 1, result.stdout + result.stderr
    assert result.stdout == ""
    assert result.stderr.startswith("tpq_query: "), result.stderr
    assert "no-such-file.parquet" in result.stderr


def test_help_exits_zero() -> None:
    result = _run(["--help"])
    assert result.returncode == 0
    assert "--file" in result.stdout


def test_threads_sets_the_cpu_pool(files: dict[str, Path]) -> None:
    result = _run(["--file", str(files["parquet"]), "--threads", "4"])
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)["cpu_threads"] == 4


def test_ipc_format_reads_the_oracle(files: dict[str, Path]) -> None:
    result = _run(["--file", str(files["oracle"]), "--format", "ipc", "--ticker", ONE])
    assert result.returncode == 0, result.stderr
    expected = pq.read_table(files["parquet"], filters=[("ticker", "=", ONE)]).num_rows
    assert json.loads(result.stdout)["rows"] == expected
