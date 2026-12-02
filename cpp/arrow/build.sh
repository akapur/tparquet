#!/usr/bin/env bash
# Builds and installs the patched Arrow C++ (Arrow and Parquet, plus the modules pyarrow
# needs in the python variant; shared libraries, dependencies from vcpkg per cpp/vcpkg.json,
# linked in statically) into target/cpp/arrow-VARIANT/install. Incremental: every run
# reconfigures (so a change of the options below reaches an existing build) and reruns ninja.
#
#   cpp/arrow/build.sh [release|asan|python]  JOBS=3 by default; needs VCPKG_ROOT
#
#   release  Release build, the default compiler, _FORTIFY_SOURCE off (see nofortify)
#   asan     clang, Debug, AddressSanitizer + UndefinedBehaviorSanitizer (ARROW_USE_ASAN/UBSAN),
#            and SanitizerCoverage (ARROW_USE_COVERAGE) so that libFuzzer targets linked
#            against it get coverage feedback from Arrow and Parquet
#   python   release plus what pyarrow needs: compute, CSV, JSON, dataset, Acero, filesystem,
#            mimalloc and jemalloc (both built into stock pyarrow wheels; mimalloc, first in
#            Arrow's list, is the default: faster below about 8 threads, jemalloc faster above,
#            ARROW_DEFAULT_MEMORY_POOL=jemalloc), RE2 and utf8proc
set -euo pipefail

variant=${1:-release}
here=$(cd "$(dirname "$0")" && pwd)
root=$(cd "$here/../.." && pwd)
src="$root/target/cpp/arrow-src"
out="$root/target/cpp/arrow-$variant"
jobs=${JOBS:-3}
capi_lib="$root/target/release/libtparquet_capi.a"

[ -n "${VCPKG_ROOT:-}" ] || { echo "build: VCPKG_ROOT is not set" >&2; exit 2; }
export VCPKG_MAX_CONCURRENCY=$jobs
# vcpkg builds ports with the cmake and ninja it pins (scripts/vcpkg-tools.json), not the
# system's: cmake 4.5 fails Boost.Locale 1.92's configure (source_group), which thrift needs
export VCPKG_FORCE_DOWNLOADED_BINARIES=1

"$here/prepare.sh" "$src"
[ -f "$capi_lib" ] || cargo build --release -p tparquet-capi --manifest-path "$root/Cargo.toml"

# Ubuntu's GCC predefines _FORTIFY_SOURCE=3, which makes each memcpy of Arrow's string
# kernels a checked call: a day's ticker column, dictionary to dense, took 2.1 s against 0.75 s
# without it and 0.67 s in the stock wheel, whose manylinux GCC has no such default (measured
# 2026-12-01; the cause of P2's G3 gap). Stock wheels ship without it, so ours do too. The
# other Ubuntu defaults (stack protector, stack-clash, CET) measured free and stay on.
nofortify="-U_FORTIFY_SOURCE -D_FORTIFY_SOURCE=0"
extra=()
case "$variant" in
    release) flags=(-DCMAKE_BUILD_TYPE=Release
                    "-DCMAKE_C_FLAGS=$nofortify" "-DCMAKE_CXX_FLAGS=$nofortify") ;;
    python) flags=(-DCMAKE_BUILD_TYPE=Release
                   "-DCMAKE_C_FLAGS=$nofortify" "-DCMAKE_CXX_FLAGS=$nofortify")
           extra=(-DARROW_COMPUTE=ON -DARROW_CSV=ON -DARROW_JSON=ON -DARROW_DATASET=ON
                  -DARROW_ACERO=ON -DARROW_FILESYSTEM=ON -DARROW_MIMALLOC=ON -DARROW_JEMALLOC=ON
                  -DARROW_WITH_RE2=ON -DARROW_WITH_UTF8PROC=ON -DARROW_RPATH_ORIGIN=ON) ;;
    asan) flags=(-DCMAKE_BUILD_TYPE=Debug -DCMAKE_C_COMPILER=clang -DCMAKE_CXX_COMPILER=clang++
                 -DARROW_USE_ASAN=ON -DARROW_USE_UBSAN=ON -DARROW_USE_COVERAGE=ON) ;;
    *) echo "build: unknown variant $variant (release|asan|python)" >&2; exit 2 ;;
esac

cmake -S "$src/cpp" -B "$out/build" -G Ninja "${flags[@]}" \
    -DCMAKE_INSTALL_PREFIX="$out/install" \
    -DCMAKE_INSTALL_LIBDIR=lib \
    -DCMAKE_TOOLCHAIN_FILE="$VCPKG_ROOT/scripts/buildsystems/vcpkg.cmake" \
    -DVCPKG_TARGET_TRIPLET=x64-linux-release \
    -DVCPKG_MANIFEST_DIR="$root/cpp" \
    -DVCPKG_INSTALLED_DIR="$root/target/cpp/vcpkg_installed" \
    -DARROW_DEPENDENCY_SOURCE=VCPKG -DARROW_DEPENDENCY_USE_SHARED=OFF \
    -DARROW_BUILD_SHARED=ON -DARROW_BUILD_STATIC=OFF \
    -DARROW_PARQUET=ON -DARROW_IPC=ON \
    -DARROW_COMPUTE=OFF -DARROW_CSV=OFF -DARROW_JSON=OFF -DARROW_DATASET=OFF \
    -DARROW_FILESYSTEM=OFF -DARROW_ACERO=OFF -DARROW_FLIGHT=OFF -DARROW_GANDIVA=OFF \
    -DARROW_JEMALLOC=OFF -DARROW_MIMALLOC=OFF -DARROW_WITH_UTF8PROC=OFF -DARROW_WITH_RE2=OFF \
    "${extra[@]}" \
    -DARROW_WITH_OPENTELEMETRY=OFF -DARROW_WITH_BACKTRACE=OFF \
    -DARROW_BUILD_TESTS=OFF -DARROW_BUILD_BENCHMARKS=OFF -DARROW_BUILD_UTILITIES=OFF \
    -DPARQUET_BUILD_EXECUTABLES=OFF -DPARQUET_BUILD_EXAMPLES=OFF \
    -DPARQUET_REQUIRE_ENCRYPTION=OFF \
    -DARROW_WITH_ZSTD=ON -DARROW_WITH_SNAPPY=ON -DARROW_WITH_LZ4=ON -DARROW_WITH_BROTLI=ON \
    -DARROW_WITH_ZLIB=ON -DARROW_WITH_BZ2=OFF \
    -DARROW_WITH_PCODEC=ON \
    -DTPARQUET_CAPI_LIB="$capi_lib" \
    -DTPARQUET_CAPI_INCLUDE_DIR="$root/rust/capi/include"
cmake --build "$out/build" -j "$jobs"
cmake --install "$out/build" > /dev/null
echo "build: Arrow ($variant) installed in $out/install"
