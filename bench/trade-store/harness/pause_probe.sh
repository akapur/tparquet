#!/usr/bin/env bash
# pa_coal full, then a pause, then pa_mem full, on one file; prints disk/size for each.
set -euo pipefail
f=$1
B=$(dirname "$(readlink -f "$0")")
ROOT=$(readlink -f "$B/../../..")
PY=${PY_STOCK:-$ROOT/target/bench/venv-stock-cp314/bin/python}
export OMP_NUM_THREADS=64 POLARS_MAX_THREADS=64 DISKS=nvme0n1,nvme1n1
size=$(stat -c %s "$f")
ratio() { "$PY" -c "import json,sys; d=json.loads(sys.argv[1]); print([round(x/$size,3) for x in d['disks']])" "$1"; }
for pause in 1 3 7 15; do
  a=$("$PY" -u "$B/readbench.py" --one "$f" full pa_coal 1 2018-06-13 | grep "^{" | tail -n 1)
  sleep "$pause"
  b=$("$PY" -u "$B/readbench.py" --one "$f" full pa_mem 1 2018-06-13 | grep "^{" | tail -n 1)
  echo "pause ${pause}s: pa_coal $(ratio "$a")  pa_mem $(ratio "$b")"
  sleep 20
done
