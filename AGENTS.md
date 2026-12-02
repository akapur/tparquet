# Working on tparquet

## Layout

| Path | What |
|---|---|
| `spec/FORMAT.md` | the file-format specification; the source of truth |
| `spec/UPSTREAM.md` | draft proposal to make PCODEC a standard Parquet codec |
| `docs/` | usage guides (`STORAGE-TIER.md`) |
| `rust/core` | `tparquet-core`: the codec payload (encode, decode), no Parquet dependency |
| `rust/capi` | C ABI over the core (`include/tparquet.h`), linked by the Arrow C++ fork |
| `rust/cread` | C reader: files as Arrow C streams (`include/tparquet_read.h`) |
| `rust/parquet` | fork of the arrow-rs `parquet` crate with the PCODEC codec; see `rust/parquet/FORK.md` |
| `rust/tparquet` | high-level Rust API (auto selection, transcode) and the `tparquet` CLI |
| `python/` | Python package: pyarrow, pandas, Polars, DuckDB |
| `polars-tparquet/` | Polars plugin package: `scan_tparquet`, `read_tparquet`, `tparquet` namespaces |
| `cpp/` | C++ library and the Arrow C++ 26.0.1 fork, a patch over the release (`cpp/arrow/FORK.md`) |
| `testdata/` | conformance vectors shared by every implementation |
| `acceptance/` | cross-language acceptance tests |

## Rules

- **TDD.** Write the failing test first, run it, see it fail for the right reason, then make it
  pass. Each commit message says which test failed first, or why no test could.
- **Every implementation passes the conformance vectors in `testdata/`.** A change to the payload
  format changes `spec/FORMAT.md` and the vectors in the same commit.
- **Mutation testing.** Rust: `cargo mutants` (config in `.cargo/mutants.toml`); Python:
  `mutmut`; C++: `cpp/mutation` (scripted mutants of the Arrow fork). A surviving mutant is a
  missing test or dead code: add the test or remove the code. Any exclusion carries a comment
  that says why.
- **The forks stay small.** Every change is listed in the fork's `FORK.md` and checked against
  upstream: `scripts/check-fork.sh` (`rust/parquet`), `scripts/check-cpp-fork.sh` (`cpp/arrow`).
- **Decoders treat payloads as untrusted.** No panics, no unbounded allocation; fuzz targets in
  `rust/core/fuzz`.
- **Releases** publish `tparquet-core`, `tparquet-parquet` (the `rust/parquet` fork) and `tparquet`
  to crates.io and the Python packages to PyPI (`RELEASING.md`); `scripts/check-publish.sh` must
  pass, and those packages' versions move together.
- Run the checks of what you changed before pushing (`make check` at the root runs everything).
