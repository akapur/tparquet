import inspect
import resource
import sys

import tparquet
import tparquet.polars

REQUIRED = {
    "tparquet.read_table": (tparquet.read_table, ["threads"]),
    "tparquet.ParquetFile.read": (tparquet.ParquetFile.read, ["threads"]),
    "tparquet.ParquetFile.stream": (tparquet.ParquetFile.stream, ["threads"]),
    "tparquet.polars.scan_parquet": (tparquet.polars.scan_parquet, ["threads"]),
    "tparquet.write_table": (
        tparquet.write_table,
        ["data_page_size", "data_page_row_count_limit", "write_batch_size", "dictionary", "statistics"],
    ),
}

missing = []
for name, (fn, params) in REQUIRED.items():
    have = inspect.signature(fn).parameters
    missing += [f"{name}({p})" for p in params if p not in have]
    print(f"== {name}")
    for line in (inspect.getdoc(fn) or "").splitlines():
        if "threads" in line or "statistics" in line:
            print(f"   {line.strip()}")

if missing:
    print("MISSING", ", ".join(missing))
    sys.exit(1)
print("OK api")
print("PEAK_RSS_KIB", resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)
print("DONE")
