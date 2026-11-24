"""readbench.py DIR LABEL  -- REPS shuffled rounds of one child per read of a rested copy (D2, D3); appends D12 rows to results.jsonl.
readbench.py --one COPYFILE QUERY READER DAY  -- the child: remount, settle, one timed read."""

import faulthandler
import gc
import json
import os
import random
import resource
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

B = Path(__file__).resolve().parent
sys.path.insert(0, str(B))

from common import COLS3, DATA, tickers  # noqa: E402

FMTS_ALL = ["base", "Z", "Z256k", "T256k", "S256k", "PT", "TS256k"]
TPQ_FMTS = {"T256k", "TS256k"}
QUERIES_ALL = ["raw", "full", "cols3", "ticker1", "tickers10"]
STD_READERS = ["pa", "pa_nopb", "pa_coal", "pa_mem", "pl", "pl_mem"]
TPQ_READERS = ["tpq_t64", "tpq_t16", "tpq_mem"]
MEM_READERS = {"pa_mem", "pl_mem", "tpq_mem"}
TIMEOUT_S = 900
HANG_DUMP_LEAD_S = 60
SETTLE_SLEEP_S = 2.0
SETTLE_POLL_S = 0.5
SETTLE_QUIET_S = 1.0
SETTLE_CAP_S = 30.0
GAP_MIN = 6 << 30
FILLER_BLOCK = 8 << 20


def readers_for(fmt: str, query: str) -> list[str]:
    if query == "raw":
        return ["os.read"]
    readers = TPQ_READERS if fmt in TPQ_FMTS else STD_READERS
    if query in ("ticker1", "tickers10"):
        return [r for r in readers if r not in MEM_READERS]
    return list(readers)


def expected_combos(fmts=FMTS_ALL) -> set[tuple[str, str, str]]:
    return {(f, q, r) for f in fmts for q in QUERIES_ALL for r in readers_for(f, q)}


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
    import polars as pl
    import pyarrow.compute as pc
    import pyarrow.dataset as ds
    import pyarrow.parquet as pq

    if reader == "pa":
        return lambda t: pq.read_table(p, filters=[("ticker", "==", t)]).num_rows
    if reader == "pa_nopb":
        return lambda t: pq.read_table(p, filters=[("ticker", "==", t)], pre_buffer=False).num_rows
    if reader == "pa_coal":
        return lambda t: ds.dataset(p, format=coal_format()).to_table(filter=pc.field("ticker") == t).num_rows
    if reader == "pl":
        return lambda t: pl.scan_parquet(p).filter(pl.col("ticker") == t).collect().height
    if reader in ("tpq_t64", "tpq_t16"):
        import tparquet.polars as tpl

        threads = 64 if reader == "tpq_t64" else 16
        return lambda t: tpl.scan_parquet(p, threads=threads).filter(pl.col("ticker") == t).collect().height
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


def make_table_reader(reader: str, p: str, cols):
    import polars as pl
    import pyarrow as pa
    import pyarrow.dataset as ds
    import pyarrow.parquet as pq
    import tparquet as tpq

    from common import WholeFile

    if reader == "pa":
        return lambda: pq.read_table(p, columns=cols).num_rows
    if reader == "pa_nopb":
        return lambda: pq.read_table(p, columns=cols, pre_buffer=False).num_rows
    if reader == "pa_coal":
        return lambda: ds.dataset(p, format=coal_format()).to_table(columns=cols).num_rows
    if reader == "pa_mem":
        return lambda: pq.read_table(pa.BufferReader(Path(p).read_bytes()), columns=cols).num_rows
    if reader == "pl":
        return lambda: pl.read_parquet(p, columns=cols).height
    if reader == "pl_mem":
        return lambda: pl.read_parquet(Path(p).read_bytes(), columns=cols).height
    if reader == "tpq_t64":
        return lambda: tpq.read_table(p, columns=cols, threads=64).num_rows
    if reader == "tpq_t16":
        return lambda: tpq.read_table(p, columns=cols, threads=16).num_rows
    if reader == "tpq_mem":
        return lambda: tpq.read_table(WholeFile(Path(p).read_bytes()), columns=cols, threads=64).num_rows
    raise ValueError(f"no table reader {reader}")


def make_query(p: str, query: str, reader: str, day: str):
    if query == "raw":
        return lambda: raw_read(p)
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
    rss_base_kib = rss_now_kib()
    remount(dataset)
    settle_timeout = wait_for_disks_to_settle(disks)
    b = disk_bytes(disks)
    w, c = time.perf_counter(), time.process_time()
    result = fn()
    wall = time.perf_counter() - w
    cpu = time.process_time() - c
    disk = disk_bytes(disks) - b
    faulthandler.cancel_dump_traceback_later()
    rec = {"wall": wall, "cpu": cpu, "disk": disk, "settle_timeout": settle_timeout, "result": result, "rss_base_kib": rss_base_kib}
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
    argv = argv or [sys.executable, "-u", str(Path(__file__).resolve()), "--one", str(p), query, reader, day]
    fmt = p.name.split(".")[1]
    with tempfile.TemporaryFile() as err:
        proc = subprocess.Popen(
            argv,
            stdout=subprocess.PIPE,
            stderr=err,
            env={**os.environ, "CHILD_TIMEOUT_S": str(timeout_s)},
        )
        fired = threading.Event()

        def kill() -> None:
            fired.set()
            proc.kill()

        timer = threading.Timer(timeout_s, kill)
        timer.start()
        out = proc.stdout.read()
        _, status, rusage = os.wait4(proc.pid, 0)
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


def parse_copies(spec: str) -> dict[str, int]:
    return {day: int(k) for day, k in (item.split(":") for item in spec.split(","))}


def copy_path(d: Path, day: str, fmt: str, j: int) -> Path:
    return d / f"{day}.{fmt}.c{j}.parquet"


def write_order(copies: dict[str, int]) -> list[tuple[str, str, int]]:
    """D2: the order run_bench.sh writes the copies in."""
    return [(day, fmt, j) for j in range(max(copies.values())) for day in copies if j < copies[day] for fmt in FMTS_ALL]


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


def parent(d: Path, label: str) -> None:
    import pyarrow.parquet as pq

    for var in ("DISKS", "DATASET", "COPIES"):
        if var not in os.environ:
            sys.exit(f"env {var} is required")
    storage, rs = label.split("-")[:2]
    reps = int(os.environ.get("REPS", "5"))
    days = os.environ.get("DAYS", "2026-10-26,2018-06-13").split(",")
    copies = parse_copies(os.environ["COPIES"])
    if missing := [day for day in days if day not in copies]:
        sys.exit(f"COPIES {os.environ['COPIES']} has no copies of {missing}")
    only = {k: set(os.environ[k].split(",")) for k in ("FMTS", "QUERIES", "READERS") if os.environ.get(k)}
    combos = []
    for day in days:
        ticks = tickers(day)
        for fmt in FMTS_ALL:
            if "FMTS" in only and fmt not in only["FMTS"]:
                continue
            p0 = copy_path(d, day, fmt, 0)
            md = pq.read_metadata(p0)
            for query in QUERIES_ALL:
                if "QUERIES" in only and query not in only["QUERIES"]:
                    continue
                needed = needed_bytes(md, query, ticks, p0.stat().st_size)
                for reader in readers_for(fmt, query):
                    if "READERS" in only and reader not in only["READERS"]:
                        continue
                    combos.append({"day": day, "fmt": fmt, "query": query, "reader": reader, "needed": needed})
    order = write_order(copies)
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
    if argv[1] == "--one":
        child(argv[2], argv[3], argv[4], argv[5])
        # Skip interpreter shutdown: after a pa_mem read, Arrow's ThreadPool::Shutdown can wait forever on a
        # worker that needs the GIL to release the BufferReader (gdb: logs/hdd-mini-smoke.pa_mem-exit-hang-gdb.txt).
        os._exit(0)
    parent(Path(argv[1]), argv[2])


if __name__ == "__main__":
    main(sys.argv)
