# Working on tparquet

The repository holds a Parquet compression codec for tick data and the pyarrow build that
carries it. Its one user is `~/Development/ETL/packages/massiveetl`.

## Layout

| Path | What |
|---|---|
| `spec/FORMAT.md` | the file-format specification; the source of truth |
| `docs/` | the trade-store measurements and decision records |
| `rust/core` | `tparquet-core`: the codec payload (encode, decode), no Parquet dependency |
| `rust/capi` | C ABI over the core (`include/tparquet.h`), linked by the Arrow C++ fork |
| `cpp/` | C++ library and the Arrow C++ 26.0.1 fork, a patch over the release (`cpp/arrow/FORK.md`); builds the pyarrow wheel |
| `testdata/` | conformance vectors |

## Rules

- **TDD.** Write the failing test first, run it, see it fail for the right reason, then make it
  pass. Each commit message says which test failed first, or why no test could.
- **Every implementation passes the conformance vectors in `testdata/`.** A change to the payload
  format changes `spec/FORMAT.md` and the vectors in the same commit. The generator that wrote
  the vectors is gone (`testdata/README.md`): new vectors are added by hand or with
  `tparquet-cpp-vectors write`.
- **Mutation testing.** Rust: `cargo mutants` (config in `.cargo/mutants.toml`); C++:
  `cpp/mutation` (scripted mutants of the Arrow fork). A surviving mutant is a missing test or
  dead code: add the test or remove the code. Any exclusion carries a comment that says why.
- **The fork stays small.** Every change is listed in `cpp/arrow/FORK.md` and checked against
  upstream with `scripts/check-cpp-fork.sh`.
- **Decoders treat payloads as untrusted.** No panics, no unbounded allocation; fuzz targets in
  `rust/core/fuzz` and `cpp/fuzz`.
- **Nothing is published.** No crates.io or PyPI releases; the pyarrow wheel is built from a
  checkout with `scripts/ci-pyarrow-wheel.sh`.
- **The Rust is temporary.** The codec stays in Rust behind `tparquet.h` until a C++
  implementation of pcodec exists; do not add Rust beyond `rust/core` and `rust/capi`.
- Run the checks of what you changed before pushing (`make check` at the root for Rust and the
  fork check, `make cpp-test` for C++).
