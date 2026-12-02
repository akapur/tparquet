# Installing tparquet

Releases publish the Rust crates to crates.io (`tparquet`, `tparquet-core`, `tparquet-parquet`)
and the Python packages to PyPI (`tparquet`, `polars-tparquet`); [`RELEASING.md`](RELEASING.md)
says how. The sections below give the registry command first. Until the first release is out,
and for the C and C++ packages, build from a checkout of this repository:

```bash
git clone https://github.com/aperiodic-io/tparquet
```

```bash
cd tparquet
```

Every command below runs from the root of that checkout unless it says otherwise. Find what
you want to do in the first table, set up the [prerequisites](#prerequisites) it lists for
your operating system, then follow its section.

| I want to... | Section | Needs |
|---|---|---|
| try tparquet on my own files from a shell | [The `tparquet` CLI](#the-tparquet-cli) | Rust |
| read and write from Python, pyarrow or pandas | [Python](#python-pyarrow-pandas) | Rust, Python 3.10+ |
| scan, read, write and sink with Polars | [Polars](#polars) | Rust, Python 3.10+ |
| query from DuckDB in Python | [DuckDB from Python](#duckdb-from-python) | Rust, Python 3.10+ |
| read and write from a Rust program | [Rust](#rust) | Rust |
| read and write from C++ with Arrow C++ | [C++](#c) | Rust, CMake, Ninja, Arrow's build dependencies |
| read from C, as an Arrow C stream | [C](#c-1) | Rust, a C compiler |

Files that tparquet writes can be read only by a reader with the PCODEC codec. A reader
without it fails with an error and never returns wrong data. `tparquet decode` writes a
standard copy for such readers (see [Troubleshooting](#troubleshooting)).

## Platforms

CI builds and tests everything on Linux x86_64 (Ubuntu 24.04). The other platforms are not
tested in CI. The table says what to expect on each.

| | Linux x86_64 | Linux arm64 | macOS (Apple silicon, Intel) | Windows |
|---|---|---|---|---|
| CLI, Rust | tested | builds | builds | builds |
| Python, Polars | tested | wheel on PyPI | wheels on PyPI | wheel on PyPI |
| C++ (Arrow fork) | tested | build scripts may work | not supported by the build scripts | not supported |
| C reader | tested | builds | builds | builds |

*builds*: pure Rust, with no platform-specific code; expected to work, but no test runs
there. *Wheel on PyPI*: the release workflow builds the wheel on that platform and checks that
it installs and reads a file there. On Windows, WSL 2
with Ubuntu 24.04 gives you the tested Linux setup for every package.

## Prerequisites

### Rust (every package)

Every package needs a Rust toolchain, version 1.88 or later, for the codec core.

Linux and macOS:

```bash
curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs | sh
```

Windows: download and run `rustup-init.exe` from <https://rustup.rs>. It also offers to
install the Visual Studio C++ Build Tools, which Rust needs on Windows.

Check it with `cargo --version`. If you already have rustup, `rustup update stable`.

### A C compiler

The Rust build compiles some C (zstd, for example), and the C reader and C++ need one too.

Debian and Ubuntu:

```bash
sudo apt-get install build-essential pkg-config git
```

Fedora and RHEL:

```bash
sudo dnf install gcc gcc-c++ make pkgconf-pkg-config git
```

macOS:

```bash
xcode-select --install
```

Windows: the Visual Studio C++ Build Tools (the rustup installer sets them up).

### Per language

| For | Install |
|---|---|
| Python, Polars | Python 3.10 or later with pip 21.3 or later (`python3 -m pip install -U pip`), or [uv](https://docs.astral.sh/uv/) |
| C++ | the Ubuntu 24.04 build tools listed under [C++](#c), and a full-clone [vcpkg](https://github.com/microsoft/vcpkg) checkout for the C/C++ libraries |

On macOS, Homebrew has Python and uv: `brew install python uv`.

## The `tparquet` CLI

Linux, macOS and Windows, from crates.io:

```bash
cargo install tparquet
```

or from a checkout:

```bash
cargo install --path rust/tparquet
```

This builds the `tparquet` binary into `~/.cargo/bin` (`%USERPROFILE%\.cargo\bin` on
Windows), which rustup puts on your `PATH`. Check it:

```bash
tparquet --help
```

```bash
tparquet inspect testdata/files/mixed.parquet
```

`tparquet encode`, `decode`, `inspect` and `verify` are shown in the
[README](README.md#try-it-on-your-own-file). To update, run the install command again. To
remove it, `cargo uninstall tparquet`.

## Python (pyarrow, pandas)

From PyPI, into the active virtual environment:

```bash
python -m pip install "tparquet[pandas]"
```

PyPI has wheels for CPython 3.10 and later on Linux (x86_64, aarch64), macOS (Apple silicon,
Intel) and Windows (x64); elsewhere pip builds the sdist, which needs a Rust toolchain. With uv:
`uv add "tparquet[pandas]"`.

From a checkout, the package is a Rust extension module built with maturin; pip downloads
maturin by itself and builds it from source, which takes a few minutes the first time:

```bash
python -m pip install "./python[pandas]"
```

The extras pull in the libraries each module needs: `pyarrow` (for `read_table` and
`ParquetFile.read`), `pandas` (`tparquet.pandas`, with pyarrow), `polars` (`tparquet.polars`)
and `duckdb` (`tparquet.duckdb`). Combine them as you need, `"./python[pandas,polars,duckdb]"`;
without extras the package has no dependencies at all.

With uv, from a checkout, in a project:

```bash
uv add ./path/to/tparquet/python --extra pandas
```

or into an existing environment:

```bash
uv pip install "./python[pandas]"
```

Without a checkout, pip can build it straight from GitHub:

```bash
python -m pip install "tparquet[pandas] @ git+https://github.com/aperiodic-io/tparquet#subdirectory=python"
```

To build a wheel to install elsewhere (on the same OS, CPU architecture and Python 3.10 or
later: the wheel is abi3), run `python -m pip wheel ./python -w dist`. Check the install:

```bash
python -c "import tparquet as tpq; print(tpq.read_table('testdata/files/mixed.parquet').num_rows)"
```

On Linux arm64, macOS and Windows, the build is the same as on Linux x86_64. If pip fails
with `can't find Rust compiler`, the Rust toolchain is not on `PATH` in that shell: open a new
shell after installing rustup, or run `. "$HOME/.cargo/env"`.

## Polars

`polars-tparquet` (`scan_tparquet`, `read_tparquet`, the `tparquet` namespaces) is pure Python
on top of the `tparquet` package and needs Polars 2.0 or later. From PyPI:

```bash
python -m pip install polars-tparquet
```

From a checkout, install both in one command, so that pip takes `tparquet` from the checkout
too (on its own, pip would look for it on PyPI):

```bash
python -m pip install ./python ./polars-tparquet
```

With uv:

```bash
uv pip install ./python ./polars-tparquet
```

From GitHub, without a checkout:

```bash
python -m pip install "tparquet @ git+https://github.com/aperiodic-io/tparquet#subdirectory=python" "polars-tparquet @ git+https://github.com/aperiodic-io/tparquet#subdirectory=polars-tparquet"
```

Check it:

```bash
python -c "import polars_tparquet as pt; print(pt.read_tparquet('testdata/files/mixed.parquet'))"
```

If you only need `scan_parquet`, `read_parquet` and `write_parquet` with Polars 1.20 or later,
`tparquet.polars` in the Python package has them: `python -m pip install "./python[polars]"`.

## DuckDB from Python

`tparquet.duckdb` reads files through the Python package and hands them to DuckDB as Arrow.

```bash
python -m pip install "./python[duckdb]"
```

```python
import duckdb
import tparquet.duckdb

con = duckdb.connect()
tparquet.duckdb.register(con, "trades", "trades.parquet")
con.sql("SELECT count(*) FROM trades")
```

## Rust

The `tparquet` crate (writer with automatic codec choice, reader, `transcode`, `inspect`,
`verify`) is built on `tparquet-parquet`, a small fork of the arrow-rs `parquet` crate 60.1.0
that adds the codec ([`rust/parquet/FORK.md`](rust/parquet/FORK.md)). From crates.io:

```toml
[dependencies]
tparquet = "1"
arrow-array = "60.1"
arrow-schema = "60.1"
```

From git or a checkout, with nothing else to add:

```toml
[dependencies]
tparquet = { git = "https://github.com/aperiodic-io/tparquet" }
```

```toml
[dependencies]
tparquet = { path = "../tparquet/rust/tparquet" }
```

`tparquet::parquet` re-exports the fork, so `tparquet::parquet::arrow::ArrowWriter` and the rest
of the `parquet` API read and write PCODEC. To use the fork directly, under its usual name:

```toml
[dependencies]
parquet = { package = "tparquet-parquet", version = "=60.1.0" }
```

Your other Arrow crates must be on arrow 60.

Crates in your build that depend on upstream
`parquet` keep upstream's crate, which does not have the codec: Cargo's `[patch]` replaces a
crate only with a package of the same name, so the fork cannot stand in for them. Read and write
PCODEC files through `tparquet` or `tparquet-parquet`.

Pin a commit with `rev = "..."` on a git dependency for reproducible builds. To use only the
page payload codec, without Parquet, depend on `tparquet-core`.

## C++

The C++ library (`tparquet::ReadTable`, `WriteTable`, `FileWriter`) is built on a fork of
Apache Arrow C++ 26.0.1, applied as a patch to the release. The build downloads the Arrow
release from dlcdn.apache.org, so it needs network access the first time. On Ubuntu 24.04,
the build tools come from apt:

```bash
sudo apt-get install cmake ninja-build ccache thrift-compiler flex bison clang libclang-rt-18-dev
```

Every C/C++ library (Arrow's dependencies and gtest) comes from vcpkg in manifest mode.
`VCPKG_ROOT` must point at a bootstrapped vcpkg checkout that is a full git clone (not
`--depth`) containing the commit that `builtin-baseline` in `cpp/vcpkg.json` names: vcpkg
resolves the baseline and the `overrides` through its git history. The manifest is
`cpp/vcpkg.json`, and the first configure installs it into `target/cpp/vcpkg_installed`; the
build stops if `VCPKG_ROOT` is unset.

```bash
export VCPKG_ROOT=/path/to/vcpkg
make -C cpp install JOBS=8
```

This builds the patched Arrow and Parquet into `target/cpp/arrow-release/install` and the
tparquet CMake package into `target/cpp/install` (allow some tens of minutes for Arrow the first
time; `JOBS` sets the parallelism). Use it from CMake:

```cmake
find_package(tparquet 0.1 REQUIRED CONFIG)
target_link_libraries(app PRIVATE tparquet::tparquet)
```

```bash
cmake -S . -B build -G Ninja -DCMAKE_PREFIX_PATH="/path/to/tparquet/target/cpp/install;/path/to/tparquet/target/cpp/arrow-release/install"
```

[`cpp/examples/downstream`](cpp/examples/downstream) is a complete project. The patched Arrow
replaces Arrow 26.0.1 in your build; it must be this one, as an upstream Arrow builds and links
but refuses PCODEC files. When you deploy, ship the patched `libarrow.so` and `libparquet.so`
from `target/cpp/arrow-release/install/lib` with your program (or set `LD_LIBRARY_PATH` to that
directory), in place of any system Arrow.

Other Linux distributions need the same tools under their own package names. The build
scripts are not written for macOS or Windows; there, use the C reader below, or the Python
package through pyarrow.

## C

`libtparquet_read` reads tparquet files as an Arrow C stream (`tparquet_read.h`), with no Arrow
C++ dependency. Linux, macOS and Windows:

```bash
cargo build --release -p tparquet-cread
```

This gives the static library `target/release/libtparquet_read.a` and the shared
`libtparquet_read.so` (`.dylib` on macOS; `tparquet_read.lib` and `tparquet_read.dll` on
Windows). Link it with your program; on Linux the static library needs the system libraries
after it:

```bash
cc app.c -I rust/cread/include target/release/libtparquet_read.a -lpthread -ldl -lm -o app
```

On macOS, `cc app.c -I rust/cread/include target/release/libtparquet_read.a -o app`. With the
C++ build above, CMake's `tparquet::read` target links it for you. For the codec payload alone
(no Parquet), `cargo build --release -p tparquet-capi` gives `libtparquet_capi` and its header
`rust/capi/include/tparquet.h`.

## Troubleshooting

| Symptom | Cause and fix |
|---|---|
| a reader without tparquet fails on a file (DuckDB's `read_parquet`: `TProtocolException: Invalid data`; pyarrow, Polars and others: an unknown or unsupported codec) | the file uses PCODEC and the reader does not have the codec. Read it with tparquet's reader for that tool, or write a standard copy: `tparquet decode in.parquet out.parquet` |
| `pip install` fails with `can't find Rust compiler` | Rust is not on `PATH` in that shell: open a new shell after installing rustup, or `. "$HOME/.cargo/env"` |
| `pip install ./polars-tparquet` (from a checkout) fails with `ERROR: No matching distribution found for tparquet` | before the first release, `tparquet` is not on PyPI: install `./python` in the same command, `pip install ./python ./polars-tparquet` |
