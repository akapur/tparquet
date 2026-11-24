import resource
import sys
from pathlib import Path

import polars as pl
import pyarrow.compute as pc
import tparquet as tpq

from common import COLS3, DATA, WholeFile, assert_same, load_source, tickers

old = "--old" in sys.argv
days = [a for a in sys.argv[1:] if a != "--old"]
if old:
    assert days == ["2018-06-13"], "--old checks only 2018-06-13"
else:
    import tparquet.polars as tpl

for day in days:
    src = load_source(day)
    ticker1 = tickers(day)[3]
    for kind in ["tpq", "tpq_256k", "z9o"]:
        p = DATA / "fmt" / f"{day}.{kind}.parquet"
        if not p.exists():
            print(f"SKIP missing {p}", flush=True)
            continue
        if old:
            got = tpq.read_table(p)
            assert_same(got, src)
            del got
            print(f"OK {p.name} read_table", flush=True)
            got = tpq.read_table(p, columns=COLS3)
            assert_same(got, src.select(COLS3))
            del got
            print(f"OK {p.name} read_table cols3", flush=True)
            continue
        for threads in (64, 16):
            got = tpq.read_table(p, threads=threads)
            assert_same(got, src)
            del got
            print(f"OK {p.name} read_table threads={threads}", flush=True)
        got = tpq.read_table(p, columns=COLS3, threads=64)
        assert_same(got, src.select(COLS3))
        del got
        print(f"OK {p.name} read_table cols3 threads=64", flush=True)
        data = Path(p).read_bytes()
        got = tpq.read_table(WholeFile(data), threads=64)
        del data
        assert_same(got, src)
        del got
        print(f"OK {p.name} read_table WholeFile threads=64", flush=True)
        got = tpl.scan_parquet(p, threads=64).filter(pl.col("ticker") == ticker1).collect()
        want = pl.from_arrow(src.filter(pc.equal(src["ticker"], ticker1)))
        assert got.equals(want), f"scan_parquet ticker {ticker1} differs"
        del got, want
        print(f"OK {p.name} scan_parquet ticker={ticker1} threads=64", flush=True)
    del src

print("PEAK_RSS_KIB", resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)
print("DONE")
