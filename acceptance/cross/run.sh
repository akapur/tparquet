#!/usr/bin/env bash
# Cross-language acceptance: every implementation reads the vectors every other one wrote.
#
#   writers: rust (testdata/), python (transcode, write_table with each policy), rust-cli
#            (tparquet encode with each policy), cpp (tparquet::FileWriter on the Arrow C++
#            fork)
#   readers: rust (gen-testdata --check), python, cpp
#
# Needs: the Rust workspace, python/.venv with the package installed (`make python-test`
# or `maturin develop`), and the C++ library (`make -C cpp build`; TPARQUET_CPP_VECTORS names
# a built tparquet-cpp-vectors instead).
# Usage: acceptance/cross/run.sh [OUT]   (default: target/cross)
set -euo pipefail

root=$(cd "$(dirname "$0")/../.." && pwd)
# cargo builds into $CARGO_TARGET_DIR when it is set
target=${CARGO_TARGET_DIR:-$root/target}
out=${1:-$root/target/cross}
py=${PYTHON:-$root/python/.venv/bin/python}
vectors="$root/acceptance/cross/vectors.py"
mkdir -p "$out"

cargo build -q --manifest-path "$root/Cargo.toml" -p tparquet --bin gen-testdata --bin tparquet
rust_check() { "$target/debug/gen-testdata" --check "$1"; }
python_check() { "$py" "$vectors" check-python "$1"; }
# the C++ CLI (cpp/, tparquet-cpp-vectors) on the Arrow C++ fork
cpp_cli=${TPARQUET_CPP_VECTORS:-$root/target/cpp/build-release/tparquet-cpp-vectors}
[ -n "${TPARQUET_CPP_VECTORS:-}" ] || make -s -C "$root/cpp" build > /dev/null
cpp_check() { "$cpp_cli" check "$1"; }

echo "== writers"
"$py" "$vectors" write-python "$out/python" "$root/testdata"
"$py" "$vectors" write-cli "$target/debug/tparquet" "$out/rust-cli" "$root/testdata"
rm -rf "$out/cpp" && "$cpp_cli" write "$out/cpp" "$root/testdata" > /dev/null

declare -A dirs=([rust]="$root/testdata" [python]="$out/python" [rust-cli]="$out/rust-cli" [cpp]="$out/cpp")
for writer in rust python rust-cli cpp; do
  for reader in rust python cpp; do
    printf '%-10s -> %-10s ' "$writer" "$reader"
    "${reader}_check" "${dirs[$writer]}"
  done
done

# every checker must also notice a difference: one changed row in a copy of the Rust vectors
echo "== the checkers fail on a changed row"
bad="$out/tampered"
rm -rf "$bad" && mkdir -p "$bad"
cp -r "$root/testdata/files" "$root/testdata/expected" "$bad/"
sed -i '2s/1/2/' "$bad/expected/temporal.jsonl"
for reader in rust python cpp; do
  if "${reader}_check" "$bad" > /dev/null 2>&1; then
    echo "$reader accepted a changed row" >&2
    exit 1
  fi
  echo "$reader: refused"
done
echo "cross-language acceptance: ok"
