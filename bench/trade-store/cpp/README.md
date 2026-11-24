# tpq_query

A C++ command-line tool that runs one query over one Parquet or Arrow IPC file through
`arrow::dataset` on the Arrow C++ fork (`cpp/arrow`), and prints how long the query took as one
JSON line. P2's gate benchmark and its correctness check call it
(`docs/plans/2026-11-22-P2-trade-store-gate.md`).

It deliberately holds **no query logic outside `arrow::dataset`**. Filtering, projection,
pre-buffering, I/O coalescing and decoding are all Arrow's. The tool builds a one-file
`FileSystemDataset`, a `ScannerBuilder` and `Scanner::ToTable`, the same C++ code path that
pyarrow's `pq.read_table(f, columns=..., filters=...)` and `ds.dataset(f).to_table(...)` run.
A C++ timing therefore measures what Python pays below the pyarrow wrapper.

## Interface

```
tpq_query --file F [--format parquet|ipc] [--columns c1,c2,...] [--ticker T]...
          [--pre-buffer on|off] [--hole-size-limit BYTES --range-size-limit BYTES]
          [--from-memory] [--threads N] [--compare-to ORACLE --oracle-format ipc|parquet]
```

| Option | Meaning |
|---|---|
| `--file F` | the file to query (required) |
| `--format` | `parquet` (default) or `ipc` (Arrow IPC file) |
| `--columns` | the columns to read; absent: every column |
| `--ticker T` | one: the filter `ticker == T`; repeated: `is_in(ticker, [...])`; absent: no filter |
| `--pre-buffer` | Parquet pre-buffering, `on` by default, as `pq.read_table` |
| `--hole-size-limit`, `--range-size-limit` | given together; they set `arrow::io::CacheOptions` with `lazy=false`, as P2's `pa_coal` reader |
| `--from-memory` | read the whole file into a buffer first (not timed), then scan an `arrow::io::BufferReader`: the decode-only measurement |
| `--threads N` | `arrow::SetCpuThreadPoolCapacity(N)`, N in [1, 2147483647]; default 64 |
| `--compare-to ORACLE` | run the same query (columns and filter) on ORACLE as well and compare the two tables with `arrow::Table::Equals`, which ignores chunk layout |
| `--oracle-format` | the format of ORACLE, `ipc` (default) or `parquet` |

Output, one JSON line on stdout:

```
{"rows": R, "wall_s": W, "cpu_s": C, "read_bytes": B, "cpu_threads": N, "io_threads": M}
```

- `wall_s` (`std::chrono::steady_clock`) and `cpu_s` (`getrusage(RUSAGE_SELF)`, user plus
  system) time the query only. That is opening the file, reading its metadata and the scan,
  as a `pq.read_table` call does. Reading the file into memory for `--from-memory` and the
  oracle query are not timed.
- `read_bytes` is the change of `read_bytes` in `/proc/self/io` across the query: what the
  process fetched from storage, 0 when the page cache holds the file. When `/proc/self/io`
  cannot be read the tool exits 1 rather than print 0.
- `cpu_threads` and `io_threads` are the capacities of Arrow's CPU and I/O thread pools.
- With `--compare-to`, the line adds `"equal": true`. On a mismatch the tool prints the first
  differing column and row to stderr, prints no JSON line and exits 1.

Exit codes: 0 on success; 1 on any Arrow error (message on stderr) or a mismatch; 2 on a usage
error. `--help` prints the usage and exits 0.

## Build and test

```
make -C cpp arrow-python                # the fork with the dataset components, once
make -C cpp pyarrow pyarrow-venv        # the fork venv the tests run in, once
membound 8G make -C cpp tpq-query-test  # builds target/cpp/build-tpq-query/tpq_query, runs the tests
```

`make -C cpp tpq-query` only configures and builds:

```
cmake -S bench/trade-store/cpp -B target/cpp/build-tpq-query -G Ninja \
  -DCMAKE_BUILD_TYPE=Release -DCMAKE_PREFIX_PATH=target/cpp/arrow-python/install
cmake --build target/cpp/build-tpq-query
```

The binary links the fork's shared libraries in `target/cpp/arrow-python/install/lib` through
its build RUNPATH, so it needs no `LD_LIBRARY_PATH`. It needs no vcpkg either: the install's
libraries carry their dependencies statically.

`test_tpq_query.py` builds a 300,000-row table shaped like the trade store, writes it with the
fork's pyarrow as Parquet (PCODEC on the int64 columns, 65,536-row row groups) and as an Arrow
IPC oracle. For each query it checks the row count against `pq.read_table`, the equality with
the oracle, and that a corrupted oracle is caught with the changed column and row named. It
checks that a missing input exits 1 and that the usage errors (a missing `--file`, a lone limit,
`--oracle-format` without `--compare-to`, a bad `--pre-buffer` or `--threads`, an unknown flag)
exit 2.
