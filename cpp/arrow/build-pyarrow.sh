#!/usr/bin/env bash
# Builds a pyarrow wheel from the fork's source tree against the python variant of the Arrow
# C++ fork (target/cpp/arrow-python/install, from `build.sh python`), with the Arrow shared
# libraries bundled into the wheel. The wheel goes to target/cpp/wheels/.
#
#   cpp/arrow/build-pyarrow.sh PYTHON   JOBS=3 by default
#
# The build never touches target/cpp/arrow-src, which stays a clean patched tree for
# `check-cpp-fork.sh --update`: it copies arrow-src/python to a fresh
# target/cpp/pyarrow-build/<python-tag>/src and builds there. Bump the local version
# (+tparquet.N) by hand when the patch changes after a wheel has been used outside the
# branch that built it; before that, a patch change rebuilds the same version in place.
set -euo pipefail

version=26.0.1+tparquet.1

[ $# -eq 1 ] || { echo "usage: build-pyarrow.sh PYTHON" >&2; exit 2; }
python=$1
here=$(cd "$(dirname "$0")" && pwd)
root=$(cd "$here/../.." && pwd)
arrow="$root/target/cpp/arrow-python/install"
[ -f "$arrow/lib/libarrow_dataset.so" ] || {
    echo "build-pyarrow: no Arrow python build in $arrow (make -C cpp arrow-python)" >&2; exit 2; }
tag=$("$python" -c 'import sys; print(f"cp{sys.version_info[0]}{sys.version_info[1]}")')
work="$root/target/cpp/pyarrow-build/$tag"

rm -rf "$work"
mkdir -p "$work" "$root/target/cpp/wheels"
cp -r "$root/target/cpp/arrow-src/python" "$work/src"

cd "$work/src"
# pyarrow's own C++ and Cython modules, built with _FORTIFY_SOURCE off as build.sh builds Arrow
CFLAGS="${CFLAGS:-} -U_FORTIFY_SOURCE -D_FORTIFY_SOURCE=0" \
CXXFLAGS="${CXXFLAGS:-} -U_FORTIFY_SOURCE -D_FORTIFY_SOURCE=0" \
ARROW_HOME="$arrow" CMAKE_PREFIX_PATH="$arrow" \
    PYARROW_BUNDLE_ARROW_CPP=ON \
    PYARROW_WITH_PARQUET=1 PYARROW_WITH_DATASET=1 PYARROW_WITH_ACERO=1 \
    SETUPTOOLS_SCM_PRETEND_VERSION="$version" \
    CMAKE_BUILD_PARALLEL_LEVEL="${JOBS:-3}" \
    uv build --wheel --python "$python" --out-dir "$root/target/cpp/wheels"
echo "build-pyarrow: pyarrow $version ($tag) in $root/target/cpp/wheels"
