import json
import os
import resource
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import numpy as np
import polars as pl
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq
import tparquet as tpq

from common import DATA, WholeFile, assert_same, load_source

OUT = DATA / "fmt2"
WRITES = DATA / "writes.jsonl"
CHILDREN_LOG = DATA / "logs" / "make_formats.children.log"
VERIFY_BATCH = 1 << 20
DECODE_REPS = 3
DELTA_COLS = ["sip_timestamp", "sequence_number"]


def _pa(level=9, rg=1048576, delta=False, dictionary="all", page=1 << 20, page_index=True, max_rows=None, encodings=None):
    spec = {"lib": "pyarrow", "level": level, "rg": rg, "delta": delta, "dict": dictionary, "page": page, "page_index": page_index}
    if encodings is not None:
        spec["encodings"] = encodings
    if max_rows is not None:
        spec["max_rows"] = max_rows
    return spec


def _tpq(page_rows=None, page_bytes=None, dictionary=None, stats=None):
    return {
        "lib": "tparquet",
        "rg": 262144,
        "base": "zstd(9)",
        "level": 8,
        "policy": "auto",
        "page_rows": page_rows,
        "page_bytes": page_bytes,
        "dict": dictionary,
        "stats": stats,
    }


CANDIDATES: dict[str, dict] = {
    "z9o": _pa(),
    "z9o_delta": _pa(delta=True),
    "z9o_tdict": _pa(dictionary="ticker"),
    "z9o_pg8m": _pa(page=8 << 20, max_rows=1048576),
    "z9o_nopi": _pa(page_index=False),
    "z3o": _pa(level=3),
    "z15o": _pa(level=15),
    "z9o_256k": _pa(rg=262144),
    "z9o_tdict_256k": _pa(rg=262144, dictionary="ticker"),
    "z9o_delta_all": _pa(encodings="delta_all"),
    "z9o_delta_all_256k": _pa(rg=262144, encodings="delta_all"),
    "z9o_bss_all": _pa(encodings="bss_all"),
    "z9o_bss_all_256k": _pa(rg=262144, encodings="bss_all"),
    "tpq_256k": _tpq(),
    "tpq_256k_pg64k": _tpq(page_rows=65536, page_bytes=16777216),
    "tpq_256k_pg256k": _tpq(page_rows=262144, page_bytes=16777216),
    "tpq_256k_tdict": _tpq(dictionary=["ticker"]),
    "tpq_256k_chunkstats": _tpq(stats="chunk"),
}

TPQ_KNOBS = {"page_rows": "data_page_row_count_limit", "page_bytes": "data_page_size", "dict": "dictionary", "stats": "statistics"}


def expand_encodings(table: pa.Table, encodings: dict | str) -> dict[str, str]:
    if isinstance(encodings, dict):
        return encodings
    numeric, string = {"delta_all": ("DELTA_BINARY_PACKED", "DELTA_BYTE_ARRAY"), "bss_all": ("BYTE_STREAM_SPLIT", "DELTA_LENGTH_BYTE_ARRAY")}[encodings]
    out = {}
    for f in table.schema:
        if pa.types.is_integer(f.type) or pa.types.is_timestamp(f.type):
            out[f.name] = numeric
        elif pa.types.is_string(f.type):
            out[f.name] = string
    return out


def ticker_runs(table: pa.Table) -> tuple[list[int], list[int]]:
    run_ends = np.asarray(pc.run_end_encode(table["ticker"].combine_chunks()).run_ends)
    return np.concatenate([[0], run_ends[:-1]]).tolist(), np.diff(np.concatenate([[0], run_ends])).tolist()


def g_snapped(runs: list[int], target: int) -> list[tuple[int, int]]:
    out, start, cur = [], 0, 0
    for n in runs:
        if cur and cur + n > target:
            out.append((start, cur))
            start, cur = start + cur, 0
        cur += n
    out.append((start, cur))
    return out


def g_per_ticker(starts: list[int], runs: list[int]) -> list[tuple[int, int]]:
    return list(zip(starts, runs))


def row_groups(table: pa.Table, spec: dict) -> list[tuple[int, int]]:
    starts, runs = ticker_runs(table)
    if spec["groups"] == "snap":
        return g_snapped(runs, spec["rg"])
    if spec["groups"] == "ticker":
        return g_per_ticker(starts, runs)
    raise ValueError(spec["groups"])


def write_spec(table: pa.Table, path: Path, spec: dict) -> None:
    if spec["lib"] == "pyarrow":
        column_encoding = {c: "DELTA_BINARY_PACKED" for c in DELTA_COLS} if spec["delta"] else None
        if "encodings" in spec:
            column_encoding = expand_encodings(table, spec["encodings"])
            use_dictionary = [c for c in table.column_names if c not in column_encoding]
        elif spec["dict"] == "ticker":
            use_dictionary = ["ticker"]
        elif spec["delta"]:
            use_dictionary = [c for c in table.column_names if c not in DELTA_COLS]
        else:
            use_dictionary = True
        max_rows = {"max_rows_per_page": spec["max_rows"]} if "max_rows" in spec else {}
        kw = {
            "compression": "zstd",
            "compression_level": spec["level"],
            "write_page_index": spec["page_index"],
            "dictionary_pagesize_limit": 1 << 20,
            "data_page_size": spec["page"],
            "use_dictionary": use_dictionary,
            "column_encoding": column_encoding,
            **max_rows,
        }
        if "stats" in spec:
            kw["write_statistics"] = spec["stats"]
        if "groups" in spec:
            with pq.ParquetWriter(str(path), table.schema, **kw) as w:
                for off, n in row_groups(table, spec):
                    w.write_table(table.slice(off, n), row_group_size=n)
        else:
            pq.write_table(table, str(path), row_group_size=spec["rg"], **kw)
    elif spec["lib"] == "tparquet":
        knobs = {TPQ_KNOBS[k]: spec[k] for k in TPQ_KNOBS if spec[k] is not None}
        if "groups" in spec:
            with tpq.Writer(
                str(path), table.schema, policy=spec["policy"], columns=spec["columns"], level=spec["level"], base=spec["base"], row_group_size=1 << 22, **knobs
            ) as w:
                for off, n in row_groups(table, spec):
                    w.write(table.slice(off, n))
                    w.flush()
        else:
            tpq.write_table(table, str(path), policy=spec["policy"], level=spec["level"], base=spec["base"], row_group_size=spec["rg"], **knobs)
    else:
        raise ValueError(spec["lib"])


def verify_streamed(path: Path, lib: str, src: pa.Table) -> None:
    if lib == "pyarrow":
        batches = pq.ParquetFile(path).iter_batches(batch_size=VERIFY_BATCH)
    else:
        batches = tpq.ParquetFile(path).iter_batches(VERIFY_BATCH, threads=64)
    offset = 0
    for b in batches:
        assert_same(pa.Table.from_batches([b]), src.slice(offset, b.num_rows))
        offset += b.num_rows
        del b
    assert offset == src.num_rows, (offset, src.num_rows)


def _median_decode(decode, data: bytes) -> float:
    walls = []
    for _ in range(DECODE_REPS):
        t0 = time.perf_counter()
        result = decode(data)
        walls.append(time.perf_counter() - t0)
        del result
    return statistics.median(walls)


def measure_decodes(path: Path, lib: str) -> dict:
    data = path.read_bytes()
    out = {"decode_pa": None, "decode_pl": None, "decode_tpq": None}
    if lib == "pyarrow":
        out["decode_pa"] = _median_decode(lambda d: pq.read_table(pa.BufferReader(d)), data)
        out["decode_pl"] = _median_decode(pl.read_parquet, data)
    else:
        out["decode_tpq"] = _median_decode(lambda d: tpq.read_table(WholeFile(d), threads=64), data)
    del data
    out["decode"] = min(v for v in out.values() if v is not None)
    return out


def col_bytes(path: Path) -> dict[str, int]:
    md = pq.read_metadata(path)
    sizes: dict[str, int] = {}
    for rg in range(md.num_row_groups):
        for i in range(md.num_columns):
            c = md.row_group(rg).column(i)
            sizes[c.path_in_schema] = sizes.get(c.path_in_schema, 0) + c.total_compressed_size
    return sizes


def write_and_verify(path: Path, spec: dict, day: str) -> float:
    src = load_source(day)
    t0 = time.perf_counter()
    write_spec(src, path, spec)
    write_s = time.perf_counter() - t0
    verify_streamed(path, spec["lib"], src)
    return write_s


def child_line(day: str, name: str, out_dir: Path, spec: dict | None) -> dict:
    # base is the existing DATA/fmt file, measured as is: it never loads the source.
    if name == "base":
        path = DATA / "fmt" / f"{day}.base.parquet"
        lib = "pyarrow"
        write_s = None
        verified = None
    else:
        assert spec is not None
        lib = spec["lib"]
        path = out_dir / f"{day}.{name}.parquet"
        write_s = write_and_verify(path, spec, day)
        verified = True
    return {
        "day": day,
        "name": name,
        "spec": spec,
        "size": path.stat().st_size,
        "write_s": write_s,
        **measure_decodes(path, lib),
        "col_bytes": col_bytes(path),
        "verified": verified,
        "rss_hwm_kib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
    }


def child_main(day: str, name: str, out_dir: str, spec_json: str) -> None:
    spec = json.loads(spec_json) or None
    print(json.dumps(child_line(day, name, Path(out_dir), spec)), flush=True)
    print("PEAK_RSS_KIB", resource.getrusage(resource.RUSAGE_SELF).ru_maxrss, flush=True)


def child_argv(day: str, name: str, out_dir: Path, spec: dict | None) -> list[str]:
    return [sys.executable, "-u", str(Path(__file__).resolve()), "--one", day, name, str(out_dir), json.dumps(spec or {})]


def last_line(path: Path) -> str:
    lines = path.read_text(errors="replace").strip().splitlines()
    return lines[-1] if lines else ""


def run_child(day: str, name: str, out_dir: Path, spec: dict | None, writes: Path, children_log: Path) -> dict:
    with tempfile.TemporaryDirectory(prefix="mf-child-") as tmp:
        out_path = Path(tmp) / "stdout"
        err_path = Path(tmp) / "stderr"
        with out_path.open("wb") as out, err_path.open("wb") as err:
            proc = subprocess.Popen(child_argv(day, name, out_dir, spec), stdout=out, stderr=err)
            _, status, usage = os.wait4(proc.pid, 0)
        proc.returncode = os.waitstatus_to_exitcode(status)
        with children_log.open("a") as log:
            log.write(f"=== {day} {name} rc={proc.returncode} ===\n{err_path.read_text(errors='replace')}")
        if proc.returncode != 0:
            print(f"CHILD FAILED {day} {name} rc={proc.returncode} rss_peak_kib={usage.ru_maxrss}: {last_line(err_path)}", flush=True)
            sys.exit(1)
        json_lines = [ln for ln in out_path.read_text().splitlines() if ln.startswith("{")]
    line = json.loads(json_lines[-1])
    line["rss_peak_kib"] = usage.ru_maxrss
    with writes.open("a") as f:
        f.write(json.dumps(line) + "\n")
    write_s = line["write_s"]
    print(
        f"{day} {name:20s} {line['size'] / 1e6:9.1f} MB  write {'-' if write_s is None else f'{write_s:.1f}s'}"
        f"  decode {line['decode']:.2f}s  verified={line['verified']}  rss_peak_kib={line['rss_peak_kib']}",
        flush=True,
    )
    return line


def main(days: list[str]) -> None:
    wanted = set(os.environ["CANDS"].split(",")) if os.environ.get("CANDS") else None
    OUT.mkdir(exist_ok=True)
    specs: dict[str, dict | None] = {"base": None, **CANDIDATES}
    for day in days:
        for name, spec in specs.items():
            if wanted is None or name in wanted:
                run_child(day, name, OUT, spec, WRITES, CHILDREN_LOG)
    print("PEAK_RSS_KIB", resource.getrusage(resource.RUSAGE_SELF).ru_maxrss, flush=True)


if __name__ == "__main__":
    if sys.argv[1:2] == ["--one"]:
        child_main(*sys.argv[2:6])
    else:
        main(sys.argv[1:])
