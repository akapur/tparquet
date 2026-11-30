"""Runs a copy of run_bench.sh with sudo/dd/sync and PY stubbed; PY runs the real readbench.parent with the reads stubbed.
Checks that DAYS, FMTS, QUERIES and READERS reach readbench.py and filter its combinations, that the copies are
written for the DAYS days only, for the FMTS formats (default Z256k T256k TS256k), in the D2 order, then filler.bin,
and that the parent reads filler whenever no remaining combination has a rested copy. FMTS sets the order of the copies
for run_bench.sh and readbench.py alike, and both reject a name readbench.py does not read. run_bench.sh refuses to
run, before it changes the dataset or writes a copy, unless BENCH_MOUNT is on BENCH_DS and no process uses it. A signal
that stops run_bench.sh, or its process group, stops every process it started, whether a child's tpq_query, a filler
read's dd or the --needed child is running. First: D7 of
docs/plans/2026-11-22-P2-trade-store-gate.md, the readers per format and query, the child's interpreter per format,
and the tpq_query argument lists of the cpp readers."""

import contextlib, json, os, shutil, signal, subprocess, sys, tempfile, time, uuid
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import readbench as rb

GIB = 1 << 30
READSET_BYTES = {"2026-10-26": 4 * GIB, "2018-06-13": GIB // 2}
# K = ceil(3 GAP_MIN / read set) + 1, the read set being the FMTS files of the day
EXPECTED_K = {"2026-10-26": 3, "2018-06-13": 13}
EXPECTED_K_2FMTS = {"2018-06-13": 19}

PA = ["pa", "pa_nopb", "pa_coal", "pa_mem", "pa_dec"]
CPP = ["cpp", "cpp_nopb", "cpp_coal", "cpp_dec"]
assert rb.FMTS_ALL == ["Z256k", "T256k", "TS256k"], rb.FMTS_ALL
for f in rb.FMTS_ALL:
    assert rb.readers_for(f, "raw") == ["os.read"]
    for q in ("full", "cols3"):
        assert rb.readers_for(f, q) == PA + CPP, (f, q, rb.readers_for(f, q))
    for q in ("ticker1", "tickers10"):
        assert rb.readers_for(f, q) == ["pa", "pa_nopb", "pa_coal", "cpp", "cpp_nopb", "cpp_coal"], (f, q)
assert rb.expected_combos() == {(f, q, r) for f in rb.FMTS_ALL for q in rb.QUERIES_ALL for r in rb.readers_for(f, q)}
assert len(rb.expected_combos()) == 3 * (1 + 9 + 9 + 6 + 6)
ROOT = HERE.parents[2]
if "PY_STOCK" not in os.environ:
    assert rb.PY_STOCK == str(ROOT / "target/bench/venv-stock-cp314/bin/python"), rb.PY_STOCK
if "PY_FORK" not in os.environ:
    assert rb.PY_FORK == str(ROOT / "target/cpp/venv-fork-cp314/bin/python"), rb.PY_FORK
if "TPQ_QUERY" not in os.environ:
    assert rb.TPQ_QUERY == str(ROOT / "target/cpp/build-tpq-query/tpq_query"), rb.TPQ_QUERY
for fmt, py in (("Z256k", rb.PY_STOCK), ("T256k", rb.PY_FORK), ("TS256k", rb.PY_FORK)):
    for reader in ("pa", "cpp_dec", "os.read"):
        argv = rb.child_argv(Path(f"/x/2018-06-13.{fmt}.c0.parquet"), "cols3", reader, "2018-06-13")
        assert argv == [py, "-u", str(HERE / "readbench.py"), "--one", f"/x/2018-06-13.{fmt}.c0.parquet", "cols3",
                        reader, "2018-06-13"], argv
T = [rb.TPQ_QUERY, "--file", "/x/f.parquet", "--threads", "64"]
assert rb.cpp_argv("cpp", "/x/f.parquet", None, None) == T
assert rb.cpp_argv("cpp", "/x/f.parquet", ["a", "b"], None) == T + ["--columns", "a,b"]
assert rb.cpp_argv("cpp_nopb", "/x/f.parquet", None, "AAPL") == T + ["--ticker", "AAPL", "--pre-buffer", "off"]
assert rb.cpp_argv("cpp_coal", "/x/f.parquet", None, "AAPL") == T + [
    "--ticker", "AAPL", "--hole-size-limit", "4194304", "--range-size-limit", "67108864"]
assert rb.cpp_argv("cpp_dec", "/x/f.parquet", ["a"], None) == T + ["--columns", "a", "--from-memory"]
print("readers, interpreters and tpq_query arguments OK")


def fmts_of(v: str | None) -> list[str] | str:
    old = os.environ.pop("FMTS", None)
    if v is not None:
        os.environ["FMTS"] = v
    try:
        return rb.fmts_env()
    except SystemExit as e:
        return f"exit: {e.code}"
    finally:
        os.environ.pop("FMTS", None)
        if old is not None:
            os.environ["FMTS"] = old


assert fmts_of(None) == rb.FMTS_ALL and fmts_of(" ") == rb.FMTS_ALL
assert fmts_of("T256k,Z256k") == ["T256k", "Z256k"], "FMTS's own order: run_bench.sh writes the copies in it"
assert fmts_of("TS256k T256k Z256k") == ["TS256k", "T256k", "Z256k"]
assert "base" in fmts_of("Z256k base") and fmts_of("Z256k base").startswith("exit: "), fmts_of("Z256k base")
assert "twice" in fmts_of("Z256k,T256k,Z256k"), fmts_of("Z256k,T256k,Z256k")
print("FMTS order and names OK")


def make_sandbox() -> tuple[Path, Path]:
    t = Path(tempfile.mkdtemp())
    (t / "readset").mkdir()
    for day, size in READSET_BYTES.items():
        for fmt in rb.FMTS_ALL + ["base"]:  # a file of an old format in readset/ is not copied
            with open(t / "readset" / f"{day}.{fmt}.parquet", "wb") as f:
                f.truncate(size)
    (t / "mnt").mkdir()
    (t / "out").mkdir()
    stubs = t / "bin"
    stubs.mkdir()
    (stubs / "sudo").write_text(
        "#!/bin/bash\n"
        f'echo "$*" >> {t}/out/sudo.log\n'
        '[[ $2 == fuser ]] && exec "${@:2}"\n'
        '[[ " $* " == *" get "* ]] && echo off\n'
        "exit 0\n"
    )
    # fuser -m DIR for a DIR that is no mount point: the processes with their cwd or an open file under DIR
    (stubs / "fuser").write_text(f"""#!{sys.executable}
import os, sys
d = sys.argv[-1]
pids = []
for p in filter(str.isdigit, os.listdir("/proc")):
    try:
        fds = os.listdir(f"/proc/{{p}}/fd")
        links = [os.readlink(f"/proc/{{p}}/cwd")] + [os.readlink(f"/proc/{{p}}/fd/{{f}}") for f in fds]
    except OSError:  # gone, or not ours
        continue
    if any(l == d or l.startswith(d + "/") for l in links):
        pids.append(p)
if not pids:
    sys.exit(1)
print(d + ":", end="", file=sys.stderr, flush=True)
print("".join(" " + p for p in pids))
""")
    # What a stop test stops: tpq_query, a filler read's dd or the --needed child.
    (t / "hung").write_text(f"#!/bin/bash\necho $$ > {t}/out/hung.pid\nexec sleep 30\n")
    (t / "hung").chmod(0o755)
    (stubs / "sync").write_text("#!/bin/bash\n")
    (stubs / "dd").write_text(
        "#!/bin/bash\n"
        "for a; do case $a in if=*) in=${a#if=} ;; of=*) of=${a#of=} ;; bs=*) bs=${a#bs=} ;; count=*) count=${a#count=} ;; esac; done\n"
        f"[[ $of == /dev/null ]] && exec {t}/hung  # a filler read\n"
        'if [[ $in == /dev/urandom ]]; then size=$(($(numfmt --from=iec "$bs") * count)); else size=$(stat -c %s "$in"); fi\n'
        'truncate -s "$size" "$of"\n'
        f'echo "${{of##*/}}" >> {t}/out/dd.log\n'
        f'[[ $in == /dev/urandom ]] && echo "$*" > {t}/out/filler_dd_args.txt\n'
        "exit 0\n"
    )
    (t / "shim.py").write_text(f"""import json, os, sys
from pathlib import Path
sys.path.insert(0, {str(HERE)!r})
import readbench as rb
args = [a for a in sys.argv[1:] if a != "-u"]
assert Path(args[0]) == Path({str(HERE / "readbench.py")!r}), args
out = Path({str(t / "out")!r})
(out / "env.json").write_text(json.dumps({{k: os.environ.get(k) for k in ("DAYS", "FMTS", "QUERIES", "READERS", "COPIES", "REPS")}}))
rb.DATA = out
rb.footer_needed = lambda p0, day, queries: dict.fromkeys(queries, 1)
rb.run_child = lambda p, query, reader, day, label, rnd: dict(
    wall=0.0, cpu=0.0, disk=0, settle_timeout=False, rss_base_kib=1, rss_peak_kib=2, result=0, timeout=False, error=None)


def fake_dd_filler(path, skip, count, disks):
    with open(out / "filler.jsonl", "a") as f:
        f.write(json.dumps([path.name, path.stat().st_size, skip, count, sorted(disks)]) + "\\n")
    return count * rb.FILLER_BLOCK


rb.dd_filler = fake_dd_filler
rb.main(args)
""")
    (stubs / "py").write_text(f'#!/bin/bash\nexec {sys.executable} {t}/shim.py "$@"\n')
    for f in stubs.iterdir():
        f.chmod(0o755)
    # script_env points BENCH_MOUNT at the sandbox; the copy names no /bench/nvme either, so a run_bench.sh that ignored
    # BENCH_MOUNT would write to the sandbox, never to /bench/nvme.
    script = (HERE / "run_bench.sh").read_text()
    assert script.count("/bench/nvme") == 1, "run_bench.sh no longer names /bench/nvme once"
    (t / "run_bench.sh").write_text(script.replace("/bench/nvme", f"{t}/mnt"))
    return t, stubs


def mount_source(path: Path) -> str:
    return subprocess.run(["findmnt", "-no", "SOURCE", "--target", str(path)], capture_output=True, text=True,
                          check=True).stdout.strip()


def script_env(t: Path, stubs: Path, env: dict[str, str]) -> dict[str, str]:
    clean = {k: v for k, v in os.environ.items()
             if k not in ("DAYS", "FMTS", "QUERIES", "READERS", "REPS", "SUFFIX", "BENCH_DS", "BENCH_MOUNT")}
    bench = {"BENCH_MOUNT": str(t / "mnt"), "BENCH_DS": mount_source(t / "mnt")}  # what the guard lets through
    return {**clean, **bench, **env, "B": str(HERE), "PY_STOCK": f"{stubs}/py", "DATA": str(t),
            "PATH": f"{stubs}:{os.environ['PATH']}"}


def run_script(t: Path, stubs: Path, env: dict[str, str]) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["bash", str(t / "run_bench.sh"), "nvme", "1M"],
        env=script_env(t, stubs, env),
        capture_output=True,
        text=True,
    )


def sudo_calls(t: Path) -> list[str]:
    log = t / "out" / "sudo.log"
    return log.read_text().splitlines() if log.exists() else []


def run_rejected(env: dict[str, str], hold: bool = False, fuser: str | None = None) -> tuple[str, int | None]:
    """run_bench.sh exits non-zero before it changes the dataset or writes a copy; returns its stderr and, with hold,
    the pid of a process that holds a file under the mount open. fuser replaces the stub fuser."""
    t, stubs = make_sandbox()
    holder = None
    try:
        if fuser is not None:
            (stubs / "fuser").write_text(fuser)
        if hold:
            (t / "mnt" / "held.parquet").touch()
            with open(t / "mnt" / "held.parquet") as f:
                holder = subprocess.Popen(["sleep", "30"], stdin=f)
        proc = run_script(t, stubs, env)
        assert proc.returncode != 0, proc.stdout[-2000:]
        assert not (t / "out" / "dd.log").exists(), "a copy was written"
        assert not [c for c in sudo_calls(t) if " set " in f" {c} "], f"the dataset was changed: {sudo_calls(t)}"
        return proc.stderr, holder and holder.pid
    finally:
        if holder:
            holder.kill()
            holder.wait()
        shutil.rmtree(t)


# The guard: a stop between a child's zfs unmount and zfs mount leaves the bench dataset unmounted, and /bench/hdd
# then a directory of the root pool, which the copies would fill; a process with an open file or its cwd on the
# dataset fails every remount as busy.
GUARDED = {"DAYS": "2018-06-13", "REPS": "1"}
err, _ = run_rejected({**GUARDED, "BENCH_DS": "spinpool/DATA/ubuntu_abebi5/bench"})
tmp_source = mount_source(Path(tempfile.gettempdir()))
assert "spinpool/DATA/ubuntu_abebi5/bench" in err and tmp_source in err, err[-2000:]
print("a mount on another dataset (the bench dataset unmounted) rejected OK")
err, _ = run_rejected({**GUARDED, "BENCH_MOUNT": "/nonexistent/bench/hdd"})
assert "/nonexistent/bench/hdd" in err, err[-2000:]
print("a mount that does not exist rejected OK")
err, holder = run_rejected(GUARDED, hold=True)
assert f"{holder} " in err and "sleep" in err, err[-2000:]
print("a mount a process holds open rejected OK")
err, _ = run_rejected(GUARDED, fuser='#!/bin/bash\necho "fuser: cannot read /proc" >&2\nexit 1\n')
assert "cannot read /proc" in err, err[-2000:]
print("a failed fuser rejected OK")


def run(env: dict[str, str]) -> tuple[dict, list[dict], list[str], list[list], str]:
    t, stubs = make_sandbox()
    try:
        proc = run_script(t, stubs, env)
        assert proc.returncode == 0, proc.stdout[-2000:] + proc.stderr[-2000:]
        assert sudo_calls(t)[0] == f"-n fuser -m {t}/mnt", "the guard ran first, and let the run through"
        assert not list((t / "mnt").iterdir()), "rs directory left behind"
        out = t / "out"
        rows = [json.loads(line) for line in (out / "results.jsonl").read_text().splitlines()]
        filler_log = out / "filler.jsonl"
        filler_reads = [json.loads(line) for line in filler_log.read_text().splitlines()] if filler_log.exists() else []
        writes = (out / "dd.log").read_text().split()
        return json.loads((out / "env.json").read_text()), rows, writes, filler_reads, (out / "filler_dd_args.txt").read_text()
    finally:
        shutil.rmtree(t)


def expected_copy_writes(days: list[str], k: dict = EXPECTED_K, fmts: list[str] = rb.FMTS_ALL) -> list[str]:
    order = rb.write_order({day: k[day] for day in days}, fmts)
    return [f"{day}.{fmt}.c{j}.parquet" for day, fmt, j in order] + ["filler.bin"]


def check_filler_dd(args: str) -> None:
    words = args.split()
    assert words[0] == "if=/dev/urandom" and words[1].endswith("/rs1M/filler.bin"), args
    assert words[2:] == ["bs=8M", f"count={rb.GAP_MIN // rb.FILLER_BLOCK}", "iflag=fullblock", "status=none"], args


def first_row_gap(row: dict, days: list[str], k: dict = EXPECTED_K, fmts: list[str] = rb.FMTS_ALL) -> int:
    order = rb.write_order({day: k[day] for day in days}, fmts)
    gaps = rb.initial_gaps(order, {c: READSET_BYTES[c[0]] for c in order}, rb.GAP_MIN)
    return gaps[(row["day"], row["fmt"], row["copy"])]


def combos(rows: list[dict]) -> set[tuple[str, str, str, str]]:
    return {(r["day"], r["fmt"], r["query"], r["reader"]) for r in rows}


filters = {"DAYS": "2018-06-13", "FMTS": "T256k,Z256k", "QUERIES": "cols3,raw", "READERS": "pa,cpp_dec,os.read"}
env, rows, writes, filler_reads, filler_args = run({**filters, "REPS": "2", "SUFFIX": "-t"})
assert {k: env[k] for k in filters} == filters, env
assert env["COPIES"] == "2018-06-13:19", "K comes from the FMTS read-set files only"
assert writes == expected_copy_writes(["2018-06-13"], EXPECTED_K_2FMTS, ["T256k", "Z256k"]), "FMTS order" + str(writes)
check_filler_dd(filler_args)
assert rows[0]["copy"] == 0 and rows[0]["gap_bytes"] == first_row_gap(
    rows[0], ["2018-06-13"], EXPECTED_K_2FMTS, ["T256k", "Z256k"]), "filler.bin, and the FMTS write order, set the initial gaps"
assert not filler_reads and all(r["filler_bytes"] == 0 for r in rows), "enough copies: no filler"
want = {
    ("2018-06-13", "Z256k", "cols3", "pa"),
    ("2018-06-13", "Z256k", "cols3", "cpp_dec"),
    ("2018-06-13", "Z256k", "raw", "os.read"),
    ("2018-06-13", "T256k", "cols3", "pa"),
    ("2018-06-13", "T256k", "cols3", "cpp_dec"),
    ("2018-06-13", "T256k", "raw", "os.read"),
}
assert len(rows) == 2 * len(want) and combos(rows) == want, sorted(combos(rows))
assert {r["label"] for r in rows} == {"nvme-1M-t"} and {r["round"] for r in rows} == {0, 1}
print("filtered run OK")

for bad, word in (("Z256k base", "base"), ("Z256k,T256k,Z256k", "twice")):
    err, _ = run_rejected({"DAYS": "2018-06-13", "FMTS": bad, "REPS": "1"})
    assert word in err, (bad, err[-2000:])
print("unknown and repeated FMTS names rejected OK")

env, rows, writes, filler_reads, filler_args = run({"REPS": "1"})
assert env["DAYS"] == "2026-10-26,2018-06-13" and env["QUERIES"] is None and env["READERS"] is None, env
assert env["FMTS"] == "Z256k T256k TS256k", env
assert env["COPIES"] == "2026-10-26:3,2018-06-13:13", env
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


# Stopping a run stops every process it started: one left holding a copy open fails the next remount as busy.
# readbench.py runs each child in its own session, which a signal to run_bench.sh's process group (a stopped
# background task, a tmux hangup, kill -- -PGID, Ctrl-C) does not reach; a signal to run_bench.sh alone does not
# reach readbench.py; a SIGKILL of readbench.py reaches none of its child, the child's tpq_query, a filler read's dd
# and the --needed child. Under nohup, a hangup stops nothing.
STOP_CHILD = (
    f"import sys; sys.path.insert(0, {str(HERE)!r}); import readbench as rb; rb.remount = lambda ds: None; "
    "rb.wait_for_disks_to_settle = lambda ds: False; rb.disk_bytes = lambda ds: 0; rb.main(sys.argv)"
)


def alive(pid: int) -> bool:
    try:
        return Path(f"/proc/{pid}/stat").read_text().rsplit(") ", 1)[1][0] != "Z"
    except FileNotFoundError:
        return False


def tagged(tag: str) -> list[int]:
    """The live processes whose environment holds STOP_TAG=tag: every process a run started with it has started."""
    key = f"STOP_TAG={tag}".encode()
    pids = []
    for d in Path("/proc").iterdir():
        with contextlib.suppress(OSError):  # gone, or not ours
            if d.name.isdigit() and key in (d / "environ").read_bytes().split(b"\0"):
                pids.append(int(d.name))
    return pids


NO_FOOTER = "rb.footer_needed = lambda p0, day, queries: dict.fromkeys(queries, 1)\n"
HANGS = {  # what hangs when the stop comes, and the shim lines that make the run reach it
    "tpq_query": NO_FOOTER,
    "a filler read's dd": NO_FOOTER + "rb.GAP_MIN = 1 << 62  # no copy rests: the first read is of filler.bin\n",
    "the --needed child": "rb.PY_FORK = os.environ['TPQ_QUERY']  # the hung script\n",
}


def stop_run(stop, hup=signal.SIG_DFL, hang: str = "tpq_query") -> tuple[int, list[int], bool, str]:
    """Starts run_bench.sh on one cpp read, in its own process group, with SIGHUP set to hup, and the HANGS[hang]
    process hung; calls stop(run_bench.sh's Popen, readbench.py's pid, the hung pid) once that runs. Returns
    run_bench.sh's exit code, the processes it started that are alive 5 s later (killed then), whether its cleanup
    ran, its output."""
    t, stubs = make_sandbox()
    try:
        out = t / "out"
        (t / "shim.py").write_text(f"""import os, sys
sys.path.insert(0, {str(HERE)!r})
import readbench as rb
args = [a for a in sys.argv[1:] if a != "-u"]
if args[1] != "--fmts":
    open({str(out / "parent.pid")!r}, "w").write(str(os.getpid()))
rb.child_argv = lambda p, query, reader, day: [
    sys.executable, "-c", {STOP_CHILD!r}, "--one", str(p), query, reader, day]
{HANGS[hang]}rb.main(args)
""")
        tag = uuid.uuid4().hex
        env = {"DAYS": "2026-10-26", "FMTS": "T256k", "QUERIES": "cols3", "READERS": "cpp", "REPS": "1",
               "TPQ_QUERY": str(t / "hung"), "STOP_TAG": tag}

        def dispositions() -> None:  # whatever the test's own: Ctrl-C reaches it, SIGHUP as nohup sets it or not
            signal.signal(signal.SIGINT, signal.SIG_DFL)
            signal.signal(signal.SIGHUP, hup)

        with open(out / "run.log", "w") as log:
            proc = subprocess.Popen(["bash", str(t / "run_bench.sh"), "nvme", "1M"], env=script_env(t, stubs, env),
                                    stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                                    start_new_session=True, preexec_fn=dispositions)
        hung = out / "hung.pid"
        deadline = time.time() + 30
        while not (hung.exists() and hung.read_text().strip()) and time.time() < deadline:
            time.sleep(0.1)
        assert hung.exists(), (hang, (out / "run.log").read_text()[-2000:])
        stop(proc, int((out / "parent.pid").read_text()), int(hung.read_text()))
        rc = proc.wait(timeout=20)
        deadline = time.time() + 5
        while (left := tagged(tag)) and time.time() < deadline:
            time.sleep(0.1)
        for pid in left:
            with contextlib.suppress(ProcessLookupError):
                os.kill(pid, signal.SIGKILL)
        return rc, left, not list((t / "mnt").iterdir()), (out / "run.log").read_text()
    finally:
        shutil.rmtree(t)


def group(sig: int):
    return lambda proc, parent, hung: os.killpg(proc.pid, sig)


for hang in HANGS:
    for name, stop, want_rc in (
        ("SIGTERM to the process group", group(signal.SIGTERM), 143),
        ("SIGHUP to the process group", group(signal.SIGHUP), 129),
        ("SIGINT to the process group (Ctrl-C)", group(signal.SIGINT), 130),
        ("SIGTERM to run_bench.sh alone", lambda proc, parent, hung: proc.send_signal(signal.SIGTERM), 143),
        ("SIGKILL to readbench.py alone", lambda proc, parent, hung: os.kill(parent, signal.SIGKILL), 137),
    ):
        rc, left, cleaned, log = stop_run(stop, hang=hang)
        assert not left, f"{name} during {hang}: {len(left)} processes outlived the run (killed now)\n{log[-2000:]}"
        assert rc == want_rc and cleaned, (name, hang, rc, cleaned, log[-2000:])
        print(f"{name} during {hang} stops every process OK")


def hangup_under_nohup(proc, parent, hung) -> None:
    os.killpg(proc.pid, signal.SIGHUP)
    time.sleep(1)
    assert proc.poll() is None and alive(parent) and alive(hung), "a hangup stopped a run under nohup"
    os.killpg(proc.pid, signal.SIGTERM)


rc, left, cleaned, log = stop_run(hangup_under_nohup, signal.SIG_IGN)
assert not left and rc == 143 and cleaned, (left, rc, cleaned, log[-2000:])
print("SIGHUP ignored under nohup OK")


# The child's record (D7): pa readers carry /proc/self/io read_bytes around the timed call and pyarrow's thread
# counts; pa_dec reads the file's bytes untimed but inside the disk count; cpp readers carry the tool's own wall_s,
# cpu_s, read_bytes and thread counts, summed over the ten reads of tickers10.
import pyarrow as pa
import pyarrow.parquet as pq

t = Path(tempfile.mkdtemp())
DAY = "2018-06-13"
TICKS = json.loads((HERE / f"tickers_{DAY}.json").read_text())
p = t / f"{DAY}.Z256k.c0.parquet"
n = 40
pq.write_table(pa.table({"ticker": [TICKS[i % 10] for i in range(n)], "sip_timestamp": list(range(n)),
                         "price_e6": list(range(n)), "size_e6": list(range(n))}), p)
os.environ.update(DISKS="sda", DATASET="none/none")
SLOW_READ_S = 1.0


def child_rec(query: str, reader: str, env: dict | None = None) -> dict:
    code = (
        f"import sys, time; sys.path.insert(0, {str(HERE)!r}); import readbench as rb; "
        "rb.remount = lambda ds: None; rb.wait_for_disks_to_settle = lambda ds: False; "
        "n = [0]; rb.disk_bytes = lambda ds: n[0]; orig = rb.read_file; "
        f"rb.read_file = lambda q: (n.__setitem__(0, n[0] + 777), time.sleep({SLOW_READ_S}), orig(q))[2]; "
        f"rb.main(['readbench.py', '--one', {str(p)!r}, {query!r}, {reader!r}, {DAY!r}])"
    )
    old = {k: os.environ.get(k) for k in (env or {})}
    os.environ.update(env or {})
    try:
        rec = rb.run_child(p, query, reader, DAY, "hdd-4M", 0, [sys.executable, "-c", code], timeout_s=120)
    finally:
        for k, v in old.items():
            os.environ.pop(k) if v is None else os.environ.__setitem__(k, v)
    assert rec["error"] is None and not rec["timeout"], rec
    return rec


rec = child_rec("cols3", "pa")
assert rec["result"] == n and rec["disk"] == 0 and isinstance(rec["read_bytes"], int), rec
assert rec["cpu_threads"] == pa.cpu_count() and rec["io_threads"] == pa.io_thread_count(), rec
rec = child_rec("cols3", "pa_mem")
assert rec["result"] == n and rec["disk"] == 777 and rec["wall"] >= SLOW_READ_S, rec
rec = child_rec("cols3", "pa_dec")
assert rec["result"] == n and rec["disk"] == 777 and rec["wall"] < SLOW_READ_S, "pa_dec: the byte read is untimed"
rec = child_rec("ticker1", "pa_coal")
assert rec["result"] == n // 10 and rec["cpu_threads"] == pa.cpu_count(), rec
print("pa child records OK")

fake = t / "fake_tpq_query"
fake.write_text(f'#!/bin/bash\necho "$*" >> {t}/tpq_args.txt\n'
                'echo \'{"rows": 4, "wall_s": 1.5, "cpu_s": 2.5, "read_bytes": 4096, "cpu_threads": 64, "io_threads": 8}\'\n')
fake.chmod(0o755)
rec = child_rec("tickers10", "cpp_coal", {"TPQ_QUERY": str(fake)})
assert rec["result"] == [4] * 10 and rec["wall"] == 15.0 and rec["cpu"] == 25.0 and rec["read_bytes"] == 40960, rec
assert rec["cpu_threads"] == 64 and rec["io_threads"] == 8 and rec["proc_wall"] >= 0, rec
calls = (t / "tpq_args.txt").read_text().splitlines()
assert calls == [" ".join(rb.cpp_argv("cpp_coal", str(p), None, tk)[1:]) for tk in TICKS], calls
real = child_rec("cols3", "cpp_dec")
assert real["result"] == n and real["disk"] == 0 and real["cpu_threads"] == 64 and real["io_threads"] > 0, real
real = child_rec("ticker1", "cpp")
assert real["result"] == n // 10, real
print("cpp child records OK")

md = pq.read_metadata(p)
cols3 = sum(md.row_group(0).column(md.schema.names.index(c)).total_compressed_size for c in ("sip_timestamp", "price_e6", "size_e6"))
assert rb.footer_needed(p, DAY, ["full", "cols3", "ticker1"]) == {"full": p.stat().st_size, "cols3": cols3,
                                                                 "ticker1": sum(md.row_group(0).column(i).total_compressed_size for i in range(md.num_columns))}
print("footer_needed (a --needed child in PY_FORK) OK")
