# tparquet

A Parquet compression codec for tick data, and the pyarrow build that reads and writes it.

The codec, PCODEC, runs [pcodec](https://github.com/pcodec/pcodec) on the numeric columns of a
Parquet file (`INT32`, `INT64`, `FLOAT`, `DOUBLE`). Everything else in the file is standard
Parquet: schema, row groups, statistics and page indexes are untouched, and other columns keep
ZSTD. The format is specified in [`spec/FORMAT.md`](spec/FORMAT.md).

The repository exists to store the trade data that
`~/Development/ETL/packages/massiveetl` writes. The trade store uses PCODEC with 256K-row row
groups; the measurements behind that choice are in
[`docs/GATE-RESULTS.md`](docs/GATE-RESULTS.md).

A reader without the codec cannot read a PCODEC file. It fails with an error and never returns
wrong data.

## What is here

| Path | What |
|---|---|
| [`spec/FORMAT.md`](spec/FORMAT.md) | the format specification |
| [`rust/core`](rust/core) | the codec: encodes and decodes one page payload, over the `pco` crate |
| [`rust/capi`](rust/capi) | its C interface ([`tparquet.h`](rust/capi/include/tparquet.h)), a static library |
| [`cpp/arrow`](cpp/arrow) | a patch to Apache Arrow C++ 26.0.1 that adds the codec ([`FORK.md`](cpp/arrow/FORK.md)), and the scripts that build Arrow and the pyarrow wheel from it |
| [`cpp/`](cpp) | a small C++ library over the patched Arrow (`tparquet::ReadTable`, `WriteTable`), and its tests |
| [`testdata/`](testdata/README.md) | conformance vectors: Parquet files with their expected rows, and page payloads |

Rust is used only for the codec (about 1,000 lines over the third-party `pco` crate). The plan
is to replace it when a C++ implementation of pcodec exists; the C interface in `tparquet.h`
is the seam.

## Use it from Python

Build the wheel and install it in place of stock pyarrow:

```sh
membound 48G scripts/ci-pyarrow-wheel.sh     # JOBS=16 at most on rey
# target/cpp/wheels/pyarrow-26.0.1+tparquet.N-cp314-cp314-linux_x86_64.whl
```

The wheel is pyarrow 26.0.1 with one more compression name:

```python
import pyarrow.parquet as pq

pq.write_table(
    table,
    "trades.parquet",
    compression={"price": "pcodec", "size": "pcodec", "ticker": "zstd"},
    use_dictionary=["ticker"],
    data_page_version="2.0",
    row_group_size=262_144,
)
table = pq.read_table("trades.parquet", columns=["sip_timestamp", "price"])
```

Reading needs nothing special: every pyarrow API that reads Parquet reads PCODEC files.

## Use it from C++

```cpp
#include <tparquet/tparquet.h>

ARROW_ASSIGN_OR_RAISE(auto table, tparquet::ReadTable("trades.parquet", {"sip_timestamp", "price"}));
```

[`cpp/README.md`](cpp/README.md) has the writer, the build and the tests.

## Development

```sh
make check            # Rust: fmt, clippy, tests, the C smoke test, and the Arrow fork check
make cpp-test         # the patched Arrow, the C++ library and its tests
make -C cpp pyarrow-test   # the tests of the pyarrow wheel (after scripts/ci-pyarrow-wheel.sh)
```

[`AGENTS.md`](AGENTS.md) has the rules of the repository.

## Origin and license

This began as a fork of [aperiodic-io/tparquet](https://github.com/aperiodic-io/tparquet) and
was cut down to the codec and the Arrow C++ integration. Apache License 2.0
([`LICENSE`](LICENSE)); `cpp/arrow` is a patch to Apache Arrow C++, see [`NOTICE`](NOTICE).
