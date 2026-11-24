"""Runs a copy of run_bench.sh with sudo/dd/sync and PY stubbed; PY runs the real readbench.parent with the reads stubbed.
Checks that DAYS, FMTS, QUERIES and READERS reach readbench.py and filter its combinations, that the copies are
written for the DAYS days only, for all D9 formats, in the D2 order, then filler.bin, and that the parent reads
filler whenever no remaining combination has a rested copy."""

import json, os, shutil, subprocess, sys, tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import readbench as rb

GIB = 1 << 30
READSET_BYTES = {"2026-10-26": 4 * GIB, "2018-06-13": GIB // 2}
EXPECTED_K = {"2026-10-26": 2, "2018-06-13": 7}


def make_sandbox() -> tuple[Path, Path]:
    t = Path(tempfile.mkdtemp())
    (t / "readset").mkdir()
    for day, size in READSET_BYTES.items():
        for fmt in rb.FMTS_ALL:
            with open(t / "readset" / f"{day}.{fmt}.parquet", "wb") as f:
                f.truncate(size)
    (t / "mnt").mkdir()
    (t / "out").mkdir()
    stubs = t / "bin"
    stubs.mkdir()
    (stubs / "sudo").write_text('#!/bin/bash\n[[ " $* " == *" get "* ]] && echo off\nexit 0\n')
    (stubs / "sync").write_text("#!/bin/bash\n")
    (stubs / "dd").write_text(
        "#!/bin/bash\n"
        "for a; do case $a in if=*) in=${a#if=} ;; of=*) of=${a#of=} ;; bs=*) bs=${a#bs=} ;; count=*) count=${a#count=} ;; esac; done\n"
        'if [[ $in == /dev/urandom ]]; then size=$(($(numfmt --from=iec "$bs") * count)); else size=$(stat -c %s "$in"); fi\n'
        'truncate -s "$size" "$of"\n'
        f'echo "${{of##*/}}" >> {t}/out/dd.log\n'
        f'[[ $in == /dev/urandom ]] && echo "$*" > {t}/out/filler_dd_args.txt\n'
        "exit 0\n"
    )
    (t / "shim.py").write_text(f"""import json, os, sys
from pathlib import Path
sys.path.insert(0, {str(HERE)!r})
import pyarrow.parquet as pq
import readbench as rb
args = [a for a in sys.argv[1:] if a != "-u"]
assert Path(args[0]) == Path({str(HERE / "readbench.py")!r}), args
out = Path({str(t / "out")!r})
(out / "env.json").write_text(json.dumps({{k: os.environ.get(k) for k in ("DAYS", "FMTS", "QUERIES", "READERS", "COPIES", "REPS")}}))
rb.B = out
pq.read_metadata = lambda p: None
rb.needed_bytes = lambda md, query, ticks, size: 1
rb.run_child = lambda p, query, reader, day, label, rnd: dict(
    wall=0.0, cpu=0.0, disk=0, settle_timeout=False, rss_base_kib=1, rss_peak_kib=2, result=0, timeout=False, error=None)


def fake_dd_filler(path, skip, count, disks):
    with open(out / "filler.jsonl", "a") as f:
        f.write(json.dumps([path.name, path.stat().st_size, skip, count, sorted(disks)]) + "\\n")
    return count * rb.FILLER_BLOCK


rb.dd_filler = fake_dd_filler
rb.parent(Path(args[1]), args[2])
""")
    (stubs / "py").write_text(f'#!/bin/bash\nexec {sys.executable} {t}/shim.py "$@"\n')
    for f in stubs.iterdir():
        f.chmod(0o755)
    script = (HERE / "run_bench.sh").read_text()
    for old, new in (
        ("PY=/home/ashwin/tmp/fmtbench-venv/bin/python\n", f"PY={stubs}/py\n"),
        ("TB=/home/ashwin/tmp/tparq-bench\n", f"TB={t}\n"),
        ("MOUNT=/bench/nvme ", f"MOUNT={t}/mnt "),
    ):
        assert script.count(old) == 1, f"run_bench.sh no longer has {old!r}"
        script = script.replace(old, new)
    (t / "run_bench.sh").write_text(script)
    return t, stubs


def run(env: dict[str, str]) -> tuple[dict, list[dict], list[str], list[list], str]:
    t, stubs = make_sandbox()
    try:
        clean = {k: v for k, v in os.environ.items() if k not in ("DAYS", "FMTS", "QUERIES", "READERS", "REPS", "SUFFIX")}
        proc = subprocess.run(
            ["bash", str(t / "run_bench.sh"), "nvme", "1M"],
            env={**clean, **env, "PATH": f"{stubs}:{os.environ['PATH']}"},
            capture_output=True,
            text=True,
        )
        assert proc.returncode == 0, proc.stdout[-2000:] + proc.stderr[-2000:]
        assert not list((t / "mnt").iterdir()), "rs directory left behind"
        out = t / "out"
        rows = [json.loads(line) for line in (out / "results.jsonl").read_text().splitlines()]
        filler_log = out / "filler.jsonl"
        filler_reads = [json.loads(line) for line in filler_log.read_text().splitlines()] if filler_log.exists() else []
        writes = (out / "dd.log").read_text().split()
        return json.loads((out / "env.json").read_text()), rows, writes, filler_reads, (out / "filler_dd_args.txt").read_text()
    finally:
        shutil.rmtree(t)


def expected_copy_writes(days: list[str]) -> list[str]:
    order = rb.write_order({day: EXPECTED_K[day] for day in days})
    return [f"{day}.{fmt}.c{j}.parquet" for day, fmt, j in order] + ["filler.bin"]


def check_filler_dd(args: str) -> None:
    words = args.split()
    assert words[0] == "if=/dev/urandom" and words[1].endswith("/rs1M/filler.bin"), args
    assert words[2:] == ["bs=8M", f"count={rb.GAP_MIN // rb.FILLER_BLOCK}", "iflag=fullblock", "status=none"], args


def first_row_gap(row: dict, days: list[str]) -> int:
    order = rb.write_order({day: EXPECTED_K[day] for day in days})
    gaps = rb.initial_gaps(order, {c: READSET_BYTES[c[0]] for c in order}, rb.GAP_MIN)
    return gaps[(row["day"], row["fmt"], row["copy"])]


def combos(rows: list[dict]) -> set[tuple[str, str, str, str]]:
    return {(r["day"], r["fmt"], r["query"], r["reader"]) for r in rows}


filters = {"DAYS": "2018-06-13", "FMTS": "Z256k,T256k,TS256k", "QUERIES": "cols3,raw", "READERS": "pa,pl,tpq_t64,os.read"}
env, rows, writes, filler_reads, filler_args = run({**filters, "REPS": "2", "SUFFIX": "-t"})
assert {k: env[k] for k in filters} == filters, env
assert env["COPIES"] == "2018-06-13:7", "K comes from all 7 read-set files, whatever FMTS is"
assert writes == expected_copy_writes(["2018-06-13"]), writes
check_filler_dd(filler_args)
assert rows[0]["copy"] == 0 and rows[0]["gap_bytes"] == first_row_gap(rows[0], ["2018-06-13"]), "filler.bin counts toward the initial gaps"
assert not filler_reads and all(r["filler_bytes"] == 0 for r in rows), "enough copies: no filler"
want = {
    ("2018-06-13", "Z256k", "cols3", "pa"),
    ("2018-06-13", "Z256k", "cols3", "pl"),
    ("2018-06-13", "Z256k", "raw", "os.read"),
    ("2018-06-13", "T256k", "cols3", "tpq_t64"),
    ("2018-06-13", "T256k", "raw", "os.read"),
    ("2018-06-13", "TS256k", "cols3", "tpq_t64"),
    ("2018-06-13", "TS256k", "raw", "os.read"),
}
assert len(rows) == 2 * len(want) and combos(rows) == want, sorted(combos(rows))
assert {r["label"] for r in rows} == {"nvme-1M-t"} and {r["round"] for r in rows} == {0, 1}
print("filtered run OK")

env, rows, writes, filler_reads, filler_args = run({"REPS": "1"})
assert env["DAYS"] == "2026-10-26,2018-06-13" and env["FMTS"] is None and env["QUERIES"] is None and env["READERS"] is None, env
assert env["COPIES"] == "2026-10-26:2,2018-06-13:7", env
assert writes == expected_copy_writes(["2026-10-26", "2018-06-13"]), writes
want = {(day, f, q, r) for day in READSET_BYTES for f, q, r in rb.expected_combos()}
assert len(rows) == len(want) and combos(rows) == want
check_filler_dd(filler_args)
assert rows[0]["copy"] == 0 and rows[0]["gap_bytes"] == first_row_gap(rows[0], ["2026-10-26", "2018-06-13"])
assert all(r["gap_bytes"] >= rb.GAP_MIN for r in rows), "every read is of a rested copy"
assert filler_reads and any(r["filler_bytes"] > 0 for r in rows), "disk=0 reads leave no copy rested: filler must be read"
assert sum(r["filler_bytes"] for r in rows) == sum(c for *_, c, _ in filler_reads) * rb.FILLER_BLOCK
blocks = rb.GAP_MIN // rb.FILLER_BLOCK
cursor = 0
for name, size, skip, count, disks in filler_reads:
    assert (name, size, disks) == ("filler.bin", rb.GAP_MIN, ["nvme0n1", "nvme1n1"]), (name, size, disks)
    assert skip == cursor and 0 < count and skip + count <= blocks, (skip, count, cursor)
    cursor = (skip + count) % blocks
print("unfiltered run OK")
