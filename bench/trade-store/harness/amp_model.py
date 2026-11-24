"""Predict disk bytes if every read fetches whole records and nothing is cached."""
import sys

import pyarrow.parquet as pq

sys.path.insert(0, sys.argv[1])
from common import COLS3  # noqa: E402

day = "2026-10-26"
for fmt in ["base", "Z", "Z256k", "T256k"]:
    p = f"/home/ashwin/tmp/tparq-bench/readset/{day}.{fmt}.parquet"
    md = pq.read_metadata(p)
    names = md.schema.names
    chunks = []
    for g in range(md.num_row_groups):
        rg = md.row_group(g)
        for i in range(md.num_columns):
            c = rg.column(i)
            start = c.dictionary_page_offset if c.has_dictionary_page and c.dictionary_page_offset else c.data_page_offset
            chunks.append((g, names[i], start, c.total_compressed_size))
    size = sum(c[3] for c in chunks)
    print(f"{fmt}: rgs={md.num_row_groups} chunks={len(chunks)} mean_chunk_KB={size / len(chunks) / 1024:.0f}")
    for query, cols in (("full", None), ("cols3", set(COLS3))):
        sel = [c for c in chunks if cols is None or c[1] in cols]
        needed = sum(c[3] for c in sel)
        for rs in (1 << 20, 256 << 10):
            per_chunk = sum(((s + n - 1) // rs - s // rs + 1) * rs for _, _, s, n in sel)
            # pre_buffer: chunks of one row group merged when gaps <= 8 KiB, ranges capped at 32 MiB
            ranges = []
            for g, _, s, n in sorted(sel, key=lambda c: c[2]):
                if ranges and ranges[-1][0] == g and s - ranges[-1][2] <= 8192 and s + n - ranges[-1][1] <= 32 << 20:
                    ranges[-1][2] = s + n
                else:
                    ranges.append([g, s, s + n])
            coalesced = sum(((e - 1) // rs - s // rs + 1) * rs for _, s, e in ranges)
            print(f"  {query:5s} rs={rs >> 10:4d}K needed_MB={needed / 1e6:7.1f}  per-chunk-reads x{per_chunk / needed:4.2f}  coalesced x{coalesced / needed:4.2f}")
