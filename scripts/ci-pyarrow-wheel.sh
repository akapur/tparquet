#!/usr/bin/env bash
# Builds the pyarrow wheel on the Arrow C++ fork (cpp/arrow) from this checkout and runs its
# tests: the one command CI (or a person) runs to know the wheel still builds and reads and
# writes PCODEC. Incremental: an existing target/cpp is reused, so a second run is fast.
#
#   scripts/ci-pyarrow-wheel.sh
#
#   PYTHON      the interpreter the wheel is built for (default: `uv python find 3.14`)
#   JOBS        build parallelism (default 3; each compile job needs about 2.5 GB)
#   VCPKG_ROOT  a full git clone of vcpkg, bootstrapped; when unset the script clones and
#               bootstraps one into target/cpp/vcpkg
#
# Steps, each a `make -C cpp` target unless said otherwise:
#   1. scripts/check-cpp-fork.sh   the patch applies to the verified release and touches only
#                                  the files FORK.md lists
#   2. arrow-python                the fork with what pyarrow needs (vcpkg dependencies)
#   3. pyarrow                     the wheel, into target/cpp/wheels
#   4. pyarrow-venv                a fresh venv with only that wheel, pytest, numpy and polars
#   5. pyarrow-test                cpp/arrow/python-tests: build flags, import, the conformance
#                                  vectors read and written through pyarrow
#   6. tpq-query-test              the C++ query tool against the same Arrow install
#   7. the wheel's path and sha256 on stdout
#
# Needs: a C++ toolchain, cmake, ninja, flex, bison, git, curl, zip, unzip, tar, pkg-config,
# cargo and uv. On rey run it under a memory cap: `membound 48G scripts/ci-pyarrow-wheel.sh`
# with JOBS at most 16.
set -euo pipefail

root=$(cd "$(dirname "$0")/.." && pwd)
t="$root/target/cpp"
jobs=${JOBS:-3}

step() { printf '\n== ci-pyarrow-wheel: %s\n' "$*"; }
fail() { echo "ci-pyarrow-wheel: $*" >&2; exit 1; }

for tool in cmake ninja flex bison git curl zip unzip tar pkg-config cargo uv; do
    command -v "$tool" >/dev/null || fail "$tool is not installed"
done

python=${PYTHON:-$(uv python find 3.14)} || fail "no CPython 3.14 (uv python install 3.14, or set PYTHON)"
[ -x "$python" ] || fail "PYTHON=$python is not an executable"

if [ -z "${VCPKG_ROOT:-}" ]; then
    export VCPKG_ROOT="$t/vcpkg"
    if [ ! -x "$VCPKG_ROOT/vcpkg" ]; then
        step "vcpkg into $VCPKG_ROOT"
        # a full clone: manifest mode resolves builtin-baseline through vcpkg's git history
        [ -d "$VCPKG_ROOT/.git" ] || git clone https://github.com/microsoft/vcpkg "$VCPKG_ROOT"
        "$VCPKG_ROOT/bootstrap-vcpkg.sh" -disableMetrics
    fi
fi
baseline=$(sed -n 's/.*"builtin-baseline": *"\([0-9a-f]*\)".*/\1/p' "$root/cpp/vcpkg.json")
[ -n "$baseline" ] || fail "no builtin-baseline in cpp/vcpkg.json"
git -C "$VCPKG_ROOT" cat-file -e "$baseline^{commit}" 2>/dev/null ||
    fail "VCPKG_ROOT=$VCPKG_ROOT does not contain the baseline $baseline of cpp/vcpkg.json (git -C \$VCPKG_ROOT fetch)"

step "check-cpp-fork"
"$root/scripts/check-cpp-fork.sh"

make_cpp() { make -C "$root/cpp" JOBS="$jobs" PYTHON="$python" "$@"; }

step "arrow-python"
make_cpp arrow-python
step "pyarrow"
make_cpp pyarrow
step "pyarrow-venv"
make_cpp pyarrow-venv
step "pyarrow-test"
make_cpp pyarrow-test
step "tpq-query-test"
make_cpp tpq-query-test

step "wheel"
version=$(sed -n 's/^version=//p' "$root/cpp/arrow/build-pyarrow.sh")
tag=$("$python" -c 'import sys; print(f"cp{sys.version_info[0]}{sys.version_info[1]}")')
wheels=("$t/wheels/pyarrow-$version-$tag-"*.whl)
[ ${#wheels[@]} -eq 1 ] && [ -f "${wheels[0]}" ] || fail "expected one wheel pyarrow-$version-$tag-*.whl in $t/wheels"
sha256sum "${wheels[0]}"
