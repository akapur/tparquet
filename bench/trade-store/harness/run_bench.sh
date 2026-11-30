#!/bin/bash
# usage: [DAYS=d1,d2] [SUFFIX=-x] [REPS=rounds, default 5] [FMTS="Z256k T256k TS256k"] [QUERIES/READERS=a,b]
#        run_bench.sh hdd|nvme RS...
# Cold reads under primarycache=metadata of the FMTS files DATA/readset/<day>.<fmt>.parquet; the caller wraps this
# script in membound. The parent runs in PY_STOCK; readbench.py picks each child's interpreter (PY_STOCK, PY_FORK).
set -euo pipefail
B=${B:-$(dirname "$(readlink -f "$0")")}
ROOT=$(readlink -f "$B/../../..")
PY=${PY_STOCK:-$ROOT/target/bench/venv-stock-cp314/bin/python}
export DATA=${DATA:-$HOME/tmp/tparq-bench/gate}
GAP_MIN=6442450944
export FMTS=${FMTS:-Z256k T256k TS256k}
# readbench.py rejects a name it does not read or a repeated one, and reads the copies in this order.
fmts=$($PY "$B/readbench.py" --fmts)
read -r -a readset_fmts <<<"$fmts"
storage=$1
shift
case $storage in
hdd)
    DS=spinpool/DATA/ubuntu_abebi5/bench MOUNT=/bench/hdd POOL=spinpool DISKS=sda,sdb,sdc,sdd,sde,sdf,sdg
    ;;
nvme)
    DS=rpool/bench MOUNT=/bench/nvme POOL=rpool DISKS=nvme0n1,nvme1n1
    ;;
*)
    echo "STORAGE must be hdd or nvme" >&2
    exit 2
    ;;
esac
for prop in compression atime; do
    v=$(sudo -n zfs get -H -o value $prop $DS)
    [[ $v == off ]] || {
        echo "$DS $prop=$v, expected off" >&2
        exit 1
    }
done
IFS=, read -r -a days <<<"${DAYS:-2026-10-26,2018-06-13}"
declare -A K
copies=""
max_k=0
for day in "${days[@]}"; do
    s=0
    for fmt in "${readset_fmts[@]}"; do
        s=$((s + $(stat -c %s "$DATA/readset/$day.$fmt.parquet")))
    done
    K[$day]=$(((3 * GAP_MIN + s - 1) / s + 1))
    copies+="${copies:+,}$day:${K[$day]}"
    if ((${K[$day]} > max_k)); then max_k=${K[$day]}; fi
    echo "=== $day: read set $s bytes, $((${K[$day]} * s)) bytes in ${K[$day]} copies"
done
sudo -n zfs set primarycache=metadata $DS
dir=""
cleanup() {
    [[ -n $dir ]] && rm -rf "$dir"
    sudo -n zfs set recordsize=1M $DS
}
trap cleanup EXIT
# A signal to this script stops readbench.py too, and its children die with it. Bash runs a trap only once its
# foreground command ends, so readbench.py runs in the background, where it ignores SIGINT: a Ctrl-C reaches it as
# SIGTERM.
rb=""
stop() {
    trap '' TERM HUP INT
    if [[ -n $rb ]]; then
        kill -TERM "$rb" 2>/dev/null || true
        wait "$rb" || true
    fi
    exit "$1"
}
trap 'stop 143' TERM
trap 'stop 129' HUP
trap 'stop 130' INT
for rs in "$@"; do
    sudo -n zfs set recordsize=$rs $DS
    dir=$MOUNT/rs$rs
    rm -rf "$dir"
    mkdir -p "$dir"
    echo "=== $storage recordsize $rs writing copies $copies $(date +%T)"
    # D2 write order: readbench.py derives each copy's initial gap from it.
    for ((j = 0; j < max_k; j++)); do
        for day in "${days[@]}"; do
            if ((j >= ${K[$day]})); then continue; fi
            for fmt in "${readset_fmts[@]}"; do
                # dd, not cp: cp within rpool block-clones the cached source blocks (D2).
                dd if="$DATA/readset/$day.$fmt.parquet" of="$dir/$day.$fmt.c$j.parquet" bs=8M status=none
            done
        done
    done
    dd if=/dev/urandom of="$dir/filler.bin" bs=8M count=$((GAP_MIN / (8 << 20))) iflag=fullblock status=none
    sync
    sudo -n zpool sync $POOL
    echo "=== $storage recordsize $rs $(date +%T)"
    OMP_NUM_THREADS=64 DISKS=$DISKS DATASET=$DS COPIES=$copies DAYS=${DAYS:-2026-10-26,2018-06-13} \
        $PY -u $B/readbench.py "$dir" "$storage-$rs${SUFFIX:-}" &
    rb=$!
    wait $rb
    rb=""
    rm -rf "$dir"
    dir=""
done
sudo -n zfs set recordsize=1M $DS
echo "recordsize=$(sudo -n zfs get -H -o value recordsize $DS) primarycache=$(sudo -n zfs get -H -o value primarycache $DS)"
