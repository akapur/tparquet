"""readbench.py DIR LABEL  -- REPS shuffled rounds of one child per read of a rested copy (D2, D3); appends D12 rows to results.jsonl.
readbench.py --one COPYFILE QUERY READER DAY  -- the child: remount, settle, one timed read.
readbench.py --needed FILE DAY QUERY...  -- one JSON object {query: needed bytes} from FILE's footer.
readbench.py --fmts  -- FMTS checked, in the order run_bench.sh writes the copies and readbench.py reads them.

The readers are D7 of docs/plans/2026-11-22-P2-trade-store-gate.md: pa, pa_nopb, pa_coal, pa_mem, pa_dec (pyarrow) and
cpp, cpp_nopb, cpp_coal, cpp_dec (TPQ_QUERY with --threads 64), on every format; the *_mem and *_dec readers on full
and cols3 only. The child runs in PY_STOCK for Z256k and PY_FORK for T256k and TS256k, whatever the reader. A pa
record carries /proc/self/io read_bytes around the timed call and pa.cpu_count(), pa.io_thread_count(); a cpp record
carries the tool's own wall_s, cpu_s, read_bytes and thread counts (summed over the reads of tickers10) as wall, cpu,
read_bytes, and the child's wall around the tool runs as proc_wall. pa_dec and cpp_dec read the file's bytes untimed,
but disk counts that read. The parent runs in PY_STOCK and takes the needed bytes from a --needed child in PY_FORK.
That child is a hedge: stock pyarrow reads a PCODEC footer and runs needed_bytes on it (names, sizes and statistics
only), but aborts ("Unsupported compression codec value: 20547") on reading ColumnChunkMetaData.compression."""

import ctypes
import faulthandler
import gc
import json
import os
import random
import resource
import signal
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

B = Path(__file__).resolve().parent
sys.path.insert(0, str(B))

from common import COLS3, DATA, tickers  # noqa: E402

ROOT = B.parents[2]
PY_STOCK = os.environ.get("PY_STOCK", str(ROOT / "target/bench/venv-stock-cp314/bin/python"))
PY_FORK = os.environ.get("PY_FORK", str(ROOT / "target/cpp/venv-fork-cp314/bin/python"))
TPQ_QUERY = os.environ.get("TPQ_QUERY", str(ROOT / "target/cpp/build-tpq-query/tpq_query"))

FMTS_ALL = ["Z256k", "T256k", "TS256k"]
TPQ_FMTS = {"T256k", "TS256k"}
QUERIES_ALL = ["raw", "full", "cols3", "ticker1", "tickers10"]
PA_READERS = ["pa", "pa_nopb", "pa_coal", "pa_mem", "pa_dec"]
CPP_READERS = ["cpp", "cpp_nopb", "cpp_coal", "cpp_dec"]
MEM_READERS = {"pa_mem", "pa_dec", "cpp_dec"}
CPP_THREADS = 64
CPP_OPTS = {
    "cpp": [],
    "cpp_nopb": ["--pre-buffer", "off"],
    "cpp_coal": ["--hole-size-limit", str(4 << 20), "--range-size-limit", str(64 << 20)],
    "cpp_dec": ["--from-memory"],
}
TIMEOUT_S = 900
HANG_DUMP_LEAD_S = 60
SETTLE_SLEEP_S = 2.0
SETTLE_POLL_S = 0.5
SETTLE_QUIET_S = 1.0
SETTLE_CAP_S = 30.0
GAP_MIN = 6 << 30
FILLER_BLOCK = 8 << 20
LIBC = ctypes.CDLL(None)
PR_SET_PDEATHSIG = 1


def readers_for(fmt: str, query: str) -> list[str]:
    if query == "raw":
        return ["os.read"]
    readers = PA_READERS + CPP_READERS
    if query in ("ticker1", "tickers10"):
        return [r for r in readers if r not in MEM_READERS]
    return readers


def expected_combos(fmts=FMTS_ALL) -> set[tuple[str, str, str]]:
    return {(f, q, r) for f in fmts for q in QUERIES_ALL for r in readers_for(f, q)}


def fmts_env() -> list[str]:
    """FMTS (commas or spaces) in its own order, the order run_bench.sh writes the copies in; FMTS_ALL when unset.
    Exits on a name not in FMTS_ALL or a name given twice: run_bench.sh calls --fmts before it writes a copy."""
    v = os.environ.get("FMTS", "").replace(",", " ").split()
    if not v:
        return list(FMTS_ALL)
    if unknown := [f for f in v if f not in FMTS_ALL]:
        sys.exit(f"FMTS {os.environ['FMTS']!r}: readbench.py does not read {unknown}, only {FMTS_ALL}")
    if len(set(v)) < len(v):
        sys.exit(f"FMTS {os.environ['FMTS']!r} names a format twice")
    return v


def child_python(fmt: str) -> str:
    return PY_FORK if fmt in TPQ_FMTS else PY_STOCK


def child_argv(p: Path, query: str, reader: str, day: str) -> list[str]:
    fmt = p.name.split(".")[1]
    return [child_python(fmt), "-u", str(Path(__file__).resolve()), "--one", str(p), query, reader, day]


def cpp_argv(reader: str, p: str, cols: list[str] | None, ticker: str | None) -> list[str]:
    argv = [TPQ_QUERY, "--file", str(p), "--threads", str(CPP_THREADS)]
    if cols:
        argv += ["--columns", ",".join(cols)]
    if ticker is not None:
        argv += ["--ticker", ticker]
    return argv + CPP_OPTS[reader]


def read_file(p: str) -> bytes:
    return Path(p).read_bytes()


def proc_read_bytes() -> int:
    for line in Path("/proc/self/io").read_text().splitlines():
        if line.startswith("read_bytes:"):
            return int(line.split()[1])
    raise RuntimeError("/proc/self/io has no read_bytes")


def disk_bytes(disks: set[str]) -> int:
    total = 0
    for line in Path("/proc/diskstats").read_text().splitlines():
        f = line.split()
        if f[2] in disks:
            total += int(f[5]) * 512
    return total


def rss_now_kib() -> int:
    resident_pages = int(Path("/proc/self/statm").read_text().split()[1])
    return resident_pages * os.sysconf("SC_PAGE_SIZE") // 1024


def remount(dataset: str) -> None:
    """D2: posix_fadvise does not evict ZFS page-cache pages; a remount does. Busy is an error."""
    gc.collect()
    for action in ("unmount", "mount"):
        r = subprocess.run(["sudo", "-n", "zfs", action, dataset], capture_output=True, text=True, check=False)
        if r.returncode != 0:
            raise RuntimeError(f"zfs {action} {dataset} failed rc={r.returncode}: {r.stderr.strip()}")


def raw_read(path: str) -> int:
    fd = os.open(path, os.O_RDONLY)
    n = 0
    try:
        while chunk := os.read(fd, 8 << 20):
            n += len(chunk)
    finally:
        os.close(fd)
    return n


def make_one_ticker_reader(reader: str, p: str):
    import pyarrow.compute as pc
    import pyarrow.dataset as ds
    import pyarrow.parquet as pq

    if reader == "pa":
        return lambda t: pq.read_table(p, filters=[("ticker", "==", t)]).num_rows
    if reader == "pa_nopb":
        return lambda t: pq.read_table(p, filters=[("ticker", "==", t)], pre_buffer=False).num_rows
    if reader == "pa_coal":
        return lambda t: ds.dataset(p, format=coal_format()).to_table(filter=pc.field("ticker") == t).num_rows
    raise ValueError(f"no ticker reader {reader}")


def coal_format():
    import pyarrow as pa
    import pyarrow.dataset as ds

    return ds.ParquetFileFormat(
        default_fragment_scan_options=ds.ParquetFragmentScanOptions(
            pre_buffer=True,
            cache_options=pa.CacheOptions(hole_size_limit=4 << 20, range_size_limit=64 << 20, lazy=False),
        )
    )


class Untimed:
    """A read whose prepare() (the file's bytes) runs before the timer starts but inside the disk count."""

    def __init__(self, prepare, timed):
        self.prepare, self.timed, self.data = prepare, timed, None

    def __call__(self):
        data, self.data = self.data, None
        return self.timed(data)


def make_table_reader(reader: str, p: str, cols):
    import pyarrow as pa
    import pyarrow.dataset as ds
    import pyarrow.parquet as pq

    if reader == "pa":
        return lambda: pq.read_table(p, columns=cols).num_rows
    if reader == "pa_nopb":
        return lambda: pq.read_table(p, columns=cols, pre_buffer=False).num_rows
    if reader == "pa_coal":
        return lambda: ds.dataset(p, format=coal_format()).to_table(columns=cols).num_rows
    if reader == "pa_mem":
        return lambda: pq.read_table(pa.BufferReader(read_file(p)), columns=cols).num_rows
    if reader == "pa_dec":
        return Untimed(lambda: read_file(p), lambda data: pq.read_table(pa.BufferReader(data), columns=cols).num_rows)
    raise ValueError(f"no table reader {reader}")


def run_cpp(reader: str, p: str, reads: list[tuple[list[str] | None, str | None]]) -> dict:
    """One TPQ_QUERY run per read; the tool's figures summed. result: the rows (a list for several reads)."""
    rows, tot = [], {"wall": 0.0, "cpu": 0.0, "read_bytes": 0}
    threads = None
    for cols, t in reads:
        out = subprocess.run(cpp_argv(reader, p, cols, t), capture_output=True, text=True, preexec_fn=die_with_parent())
        if out.returncode != 0:
            raise RuntimeError(f"tpq_query rc={out.returncode}: {out.stderr.strip()[-500:]}")
        r = json.loads(out.stdout.strip().splitlines()[-1])
        rows.append(r["rows"])
        tot["wall"] += r["wall_s"]
        tot["cpu"] += r["cpu_s"]
        tot["read_bytes"] += r["read_bytes"]
        threads = {"cpu_threads": r["cpu_threads"], "io_threads": r["io_threads"]}
    return {"result": rows[0] if len(rows) == 1 else rows, **tot, **threads}


def make_cpp_query(p: str, query: str, reader: str, day: str):
    ticks = tickers(day)
    reads = {"full": [(None, None)], "cols3": [(COLS3, None)], "ticker1": [(None, ticks[3])],
             "tickers10": [(None, t) for t in ticks]}[query]
    return lambda: run_cpp(reader, p, reads)


def make_query(p: str, query: str, reader: str, day: str):
    if query == "raw":
        return lambda: raw_read(p)
    if reader in CPP_READERS:
        return make_cpp_query(p, query, reader, day)
    if query in ("full", "cols3"):
        return make_table_reader(reader, p, None if query == "full" else COLS3)
    one = make_one_ticker_reader(reader, p)
    ticks = tickers(day)
    if query == "ticker1":
        return lambda: one(ticks[3])
    if query == "tickers10":
        return lambda: [one(t) for t in ticks]
    raise ValueError(f"no query {query}")


def wait_for_disks_to_settle(disks: set[str]) -> bool:
    """D2: let ZFS prefetch issued by the previous read land before measuring. Returns True on the 30 s cap."""
    time.sleep(SETTLE_SLEEP_S)
    deadline = time.monotonic() + SETTLE_CAP_S
    last = disk_bytes(disks)
    last_change = time.monotonic()
    while True:
        time.sleep(SETTLE_POLL_S)
        now = time.monotonic()
        cur = disk_bytes(disks)
        if cur != last:
            last, last_change = cur, now
        elif now - last_change >= SETTLE_QUIET_S:
            return False
        if now >= deadline:
            return True


def arm_hang_dump(timeout_s: float) -> None:
    faulthandler.dump_traceback_later(timeout_s - HANG_DUMP_LEAD_S, exit=False, file=sys.stderr)


def child(p: str, query: str, reader: str, day: str) -> None:
    arm_hang_dump(float(os.environ["CHILD_TIMEOUT_S"]))
    disks = set(os.environ["DISKS"].split(","))
    dataset = os.environ["DATASET"]
    fn = make_query(p, query, reader, day)
    prepare = getattr(fn, "prepare", None)
    rss_base_kib = rss_now_kib()
    remount(dataset)
    settle_timeout = wait_for_disks_to_settle(disks)
    b = disk_bytes(disks)
    if prepare is not None:
        fn.data = prepare()
    io0 = proc_read_bytes()
    w, c = time.perf_counter(), time.process_time()
    result = fn()
    wall = time.perf_counter() - w
    cpu = time.process_time() - c
    io = proc_read_bytes() - io0
    disk = disk_bytes(disks) - b
    faulthandler.cancel_dump_traceback_later()
    rec = {"wall": wall, "cpu": cpu, "disk": disk, "settle_timeout": settle_timeout, "result": result, "rss_base_kib": rss_base_kib}
    if reader in CPP_READERS:
        rec.update(result, proc_wall=wall)
    else:
        import pyarrow as pa

        rec.update(read_bytes=io, cpu_threads=pa.cpu_count(), io_threads=pa.io_thread_count())
    print(json.dumps(rec), flush=True)
    print(f"PEAK_RSS_KIB {resource.getrusage(resource.RUSAGE_SELF).ru_maxrss}", flush=True)


def needed_bytes(md, query: str, ticks: list[str], size: int) -> int:
    if query in ("raw", "full"):
        return size
    names = md.schema.names
    if query == "cols3":
        idx = [names.index(c) for c in COLS3]
        return sum(md.row_group(g).column(i).total_compressed_size for g in range(md.num_row_groups) for i in idx)
    ti = names.index("ticker")

    def for_ticker(t: str) -> int:
        n = 0
        for g in range(md.num_row_groups):
            rg = md.row_group(g)
            s = rg.column(ti).statistics
            if s is None or not s.has_min_max or s.min <= t <= s.max:
                n += sum(rg.column(i).total_compressed_size for i in range(md.num_columns))
        return n

    if query == "ticker1":
        return for_ticker(ticks[3])
    return sum(for_ticker(t) for t in ticks)


def run_child(
    p: Path,
    query: str,
    reader: str,
    day: str,
    label: str,
    rnd: int,
    argv: list[str] | None = None,
    timeout_s: float | None = None,
) -> dict:
    timeout_s = TIMEOUT_S if timeout_s is None else timeout_s
    argv = argv or child_argv(p, query, reader, day)
    fmt = p.name.split(".")[1]
    with tempfile.TemporaryFile() as err:
        # Its own session, so that a kill reaches what the child started too (a cpp reader's tpq_query), which
        # would otherwise keep the copy open and fail the next child's remount as busy. A signal to this process's
        # group does not reach that session: the child dies with this process instead, and tpq_query with the child.
        proc = subprocess.Popen(
            argv,
            stdout=subprocess.PIPE,
            stderr=err,
            env={**os.environ, "CHILD_TIMEOUT_S": str(timeout_s)},
            start_new_session=True,
            preexec_fn=die_with_parent(),
        )
        fired = threading.Event()

        def kill() -> None:
            fired.set()
            kill_group(proc.pid)

        timer = threading.Timer(timeout_s, kill)
        timer.start()
        try:
            out = proc.stdout.read()
            _, status, rusage = os.wait4(proc.pid, 0)
        except BaseException:
            kill_group(proc.pid)  # a Ctrl-C of the terminal no longer reaches the child's session
            raise
        finally:
            timer.cancel()
        code = os.waitstatus_to_exitcode(status)
        proc.returncode = code
        proc.stdout.close()
        timed_out = fired.is_set()
        if timed_out:
            (DATA / "logs").mkdir(parents=True, exist_ok=True)
            err.seek(0)
            (DATA / "logs" / f"timeout-{label}-r{rnd}-{day}-{fmt}-{query}-{reader}.txt").write_bytes(err.read())
        rec = {"wall": None, "cpu": None, "disk": None, "settle_timeout": None, "result": None, "rss_base_kib": None}
        rec.update(dict.fromkeys(RECORD_EXTRA))
        error = None
        if not timed_out and code != 0:
            err.seek(0)
            lines = err.read().decode(errors="replace").strip().splitlines()
            error = f"exit {code}: {lines[-1] if lines else ''}"
        elif not timed_out:
            json_lines = [l for l in out.decode(errors="replace").splitlines() if l.startswith("{")]
            if len(json_lines) != 1:
                error = f"expected one JSON line, got {len(json_lines)}"
            else:
                rec.update(json.loads(json_lines[0]))
    rec.update(rss_peak_kib=rusage.ru_maxrss, timeout=timed_out, error=error)
    return rec


RECORD_EXTRA = ("read_bytes", "cpu_threads", "io_threads", "proc_wall")


def kill_group(pgid: int) -> None:
    try:
        os.killpg(pgid, signal.SIGKILL)
    except ProcessLookupError:
        pass


def die_with_parent():
    """A preexec_fn: the process gets SIGKILL (PR_SET_PDEATHSIG) when the thread that started it ends; from the main
    thread, when this process dies, of whatever cause, SIGKILL included."""
    parent = os.getpid()

    def preexec() -> None:
        LIBC.prctl(PR_SET_PDEATHSIG, signal.SIGKILL)
        if os.getppid() != parent:  # this one died before the prctl
            os._exit(1)

    return preexec


def parse_copies(spec: str) -> dict[str, int]:
    return {day: int(k) for day, k in (item.split(":") for item in spec.split(","))}


def copy_path(d: Path, day: str, fmt: str, j: int) -> Path:
    return d / f"{day}.{fmt}.c{j}.parquet"


def write_order(copies: dict[str, int], fmts: list[str] = FMTS_ALL) -> list[tuple[str, str, int]]:
    """D2: the order run_bench.sh writes the copies of the fmts formats in."""
    return [(day, fmt, j) for j in range(max(copies.values())) for day in copies if j < copies[day] for fmt in fmts]


def initial_gaps(
    order: list[tuple[str, str, int]], sizes: dict[tuple[str, str, int], int], filler_size: int
) -> dict[tuple[str, str, int], int]:
    gaps = {}
    written_after = filler_size
    for c in reversed(order):
        gaps[c] = written_after
        written_after += sizes[c]
    return gaps


def dd_filler(path: Path, skip: int, count: int, disks: set[str]) -> int:
    b = disk_bytes(disks)
    subprocess.run(
        ["dd", f"if={path}", "iflag=direct", "bs=8M", f"skip={skip}", f"count={count}", "of=/dev/null", "status=none"],
        check=True,
        preexec_fn=die_with_parent(),  # a dd left reading filler.bin fails the next remount as busy
    )
    return disk_bytes(disks) - b


class Filler:
    """D2: junk reads of filler.bin; one dd never crosses the end of the file, so the cursor wraps there."""

    def __init__(self, path: Path, disks: set[str]) -> None:
        self.path = path
        self.disks = disks
        self.blocks = path.stat().st_size // FILLER_BLOCK
        self.cursor = 0

    def read(self, nbytes: int) -> int:
        count = min(-(-nbytes // FILLER_BLOCK), self.blocks - self.cursor)
        f = dd_filler(self.path, self.cursor, count, self.disks)
        self.cursor = (self.cursor + count) % self.blocks
        return f


def rested_copy(gaps: dict, copies: dict[str, int], day: str, fmt: str) -> int:
    return max(range(copies[day]), key=lambda j: gaps[(day, fmt, j)])


def first_rested(remaining: list[dict], gaps: dict, copies: dict[str, int]) -> int | None:
    for i, c in enumerate(remaining):
        if gaps[(c["day"], c["fmt"], rested_copy(gaps, copies, c["day"], c["fmt"]))] >= GAP_MIN:
            return i
    return None


def pick_next(remaining: list[dict], gaps: dict, copies: dict[str, int], filler: Filler) -> tuple[int, int]:
    """D3: returns the index of the next combination and the filler disk bytes read to give it a rested copy."""
    filler_bytes = 0
    while (i := first_rested(remaining, gaps, copies)) is None:
        largest = max(gaps[(c["day"], c["fmt"], j)] for c in remaining for j in range(copies[c["day"]]))
        f = filler.read(GAP_MIN - largest)
        if f <= 0:
            raise RuntimeError(f"a read of {filler.path} moved {f} disk bytes, so no copy can rest")
        for c in gaps:
            gaps[c] += f
        filler_bytes += f
    return i, filler_bytes


def record_read(gaps: dict, read: tuple[str, str, int], disk: int) -> None:
    for c in gaps:
        gaps[c] = 0 if c == read else gaps[c] + disk


def footer_needed(p0: Path, day: str, queries: list[str]) -> dict[str, int]:
    """needed_bytes of each query from p0's footer, by a --needed child in PY_FORK.

    A hedge: stock pyarrow reads a PCODEC footer, but aborts on reading a PCODEC chunk's
    ColumnChunkMetaData.compression, which needed_bytes does not read today."""
    # die_with_parent: a --needed child left with the copy open fails the next remount as busy
    out = subprocess.run([PY_FORK, "-u", str(Path(__file__).resolve()), "--needed", str(p0), day, *queries],
                         capture_output=True, text=True, check=True, preexec_fn=die_with_parent())
    return json.loads(out.stdout.strip().splitlines()[-1])


def needed_main(p: str, day: str, queries: list[str]) -> None:
    import pyarrow.parquet as pq

    md = pq.read_metadata(p)
    size = Path(p).stat().st_size
    print(json.dumps({q: needed_bytes(md, q, tickers(day), size) for q in queries}), flush=True)


def parent(d: Path, label: str) -> None:
    for var in ("DISKS", "DATASET", "COPIES"):
        if var not in os.environ:
            sys.exit(f"env {var} is required")
    storage, rs = label.split("-")[:2]
    reps = int(os.environ.get("REPS", "5"))
    days = os.environ.get("DAYS", "2026-10-26,2018-06-13").split(",")
    copies = parse_copies(os.environ["COPIES"])
    if missing := [day for day in days if day not in copies]:
        sys.exit(f"COPIES {os.environ['COPIES']} has no copies of {missing}")
    only = {k: set(os.environ[k].split(",")) for k in ("QUERIES", "READERS") if os.environ.get(k)}
    fmts = fmts_env()
    queries = [q for q in QUERIES_ALL if "QUERIES" not in only or q in only["QUERIES"]]
    combos = []
    for day in days:
        for fmt in fmts:
            needed_of = footer_needed(copy_path(d, day, fmt, 0), day, queries)
            for query in queries:
                needed = needed_of[query]
                for reader in readers_for(fmt, query):
                    if "READERS" in only and reader not in only["READERS"]:
                        continue
                    combos.append({"day": day, "fmt": fmt, "query": query, "reader": reader, "needed": needed})
    order = write_order(copies, fmts)
    filler = Filler(d / "filler.bin", set(os.environ["DISKS"].split(",")))
    gaps = initial_gaps(order, {c: copy_path(d, *c).stat().st_size for c in order}, filler.path.stat().st_size)
    print(f"{label}: {len(combos)} combinations x {reps} rounds; copies {copies}", flush=True)
    for rnd in range(reps):
        remaining = combos.copy()
        random.Random(f"{label}:{rnd}").shuffle(remaining)
        for run_order in range(len(combos)):
            i, filler_bytes = pick_next(remaining, gaps, copies, filler)
            c = remaining.pop(i)
            j = rested_copy(gaps, copies, c["day"], c["fmt"])
            gap_bytes = gaps[(c["day"], c["fmt"], j)]
            p = copy_path(d, c["day"], c["fmt"], j)
            st = p.stat()
            rec = run_child(p, c["query"], c["reader"], c["day"], label, rnd)
            record_read(gaps, (c["day"], c["fmt"], j), rec["disk"] or 0)
            row = {
                "label": label,
                "storage": storage,
                "rs": rs,
                "day": c["day"],
                "fmt": c["fmt"],
                "query": c["query"],
                "reader": c["reader"],
                "round": rnd,
                "order": run_order,
                "copy": j,
                "gap_bytes": gap_bytes,
                "filler_bytes": filler_bytes,
                "wall": rec["wall"],
                "cpu": rec["cpu"],
                "disk": rec["disk"],
                **{k: rec.get(k) for k in RECORD_EXTRA},
                "settle_timeout": rec["settle_timeout"],
                "rss_base_kib": rec["rss_base_kib"],
                "rss_peak_kib": rec["rss_peak_kib"],
                "result": rec["result"],
                "needed": c["needed"],
                "size": st.st_size,
                "alloc": st.st_blocks * 512,
                "timeout": rec["timeout"],
                "error": rec["error"],
            }
            with open(DATA / "results.jsonl", "a") as f:
                f.write(json.dumps(row) + "\n")
            print(json.dumps(row), flush=True)
    print(f"PEAK_RSS_KIB {resource.getrusage(resource.RUSAGE_SELF).ru_maxrss}", flush=True)


def main(argv: list[str]) -> None:
    if argv[1] == "--fmts":
        print(" ".join(fmts_env()), flush=True)
        return
    if argv[1] == "--needed":
        needed_main(argv[2], argv[3], argv[4:])
        return
    if argv[1] == "--one":
        child(argv[2], argv[3], argv[4], argv[5])
        # Skip interpreter shutdown: after a pa_mem read, Arrow's ThreadPool::Shutdown can wait forever on a
        # worker that needs the GIL to release the BufferReader (gdb: logs/hdd-mini-smoke.pa_mem-exit-hang-gdb.txt).
        os._exit(0)
    parent(Path(argv[1]), argv[2])


if __name__ == "__main__":
    main(sys.argv)
