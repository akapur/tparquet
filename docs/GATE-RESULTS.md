# Trade-store gate results (P2)

> The harness these results came from (`bench/trade-store/`, with `tpq_query`) and the other
> packages this report names (`rust/cread`, the Python package) were removed from the
> repository after the format decision. They are in git history up to commit `4fa0254`; the
> harness began as a copy of `~/Development/ETL/tmp/fmtbench/`.

**Verdict: FAIL.** G3 fails on 2026-10-26: forked pyarrow reads ten tickers from T256k in 1.061×
the time stock pyarrow takes on Z256k, and the limit is 1.00. G1, G2, G4, G5, G6 and G7 pass.

A second run on the fixed build (2026-12-01, `586c4fb`) passes G3 at 0.990 and fails G5 tickers10
at 0.113: `tpq_query` is 3–14% slower than pyarrow on cold tickers10 reads and as fast warm.
The format decision follows the run. See "Second run" at the end.

The plan is `docs/plans/2026-11-22-P2-trade-store-gate.md` (decisions D1–D9). This report states
the figures and nothing more: it recommends no fix. Every number in it comes from the output of
`gate.py hdd-4M` (also written to `~/tmp/tparq-bench/gate/gate-hdd-4M.md`) or from a named log line
in `~/tmp/tparq-bench/gate/logs/`. The few ratios not printed by `gate.py` are computed from its
medians, and both operands are shown.

## Setup

| | |
|---|---|
| Date of the cold run | 2026-11-30, 13:45 (`cold-hdd-4M.log`) to 14:58 (the log file's modification time) |
| Commit | `f39d133287f2e5a8462a2842614118c57da95c69` (branch `arrow-fork-pyarrow`) |
| Wheel | `pyarrow-26.0.1+tparquet.1-cp314-cp314-linux_x86_64.whl` (fork venv `target/cpp/venv-fork-cp314`); Z256k read by stock pyarrow 26.0.1 (`target/bench/venv-stock-cp314`) |
| C++ reader | `target/cpp/build-tpq-query/tpq_query` (Arrow C++ 26.0.1 + PCODEC) |
| Host and storage | rey; `spinpool` HDD pool, bench dataset at recordsize 4M, primarycache=metadata (restored to `recordsize=1M primarycache=metadata` afterwards, per the log's last lines) |
| Rounds | REPS=5 shuffled rounds; 186 (day, fmt, query, reader) combinations × 5 = 930 rows, label `hdd-4M` |
| Copies | 6 copies of the 2026-10-26 read set and 18 of the 2018-06-13 read set (`cold-hdd-4M.log`) |
| Threads | every row: `cpu_threads` 64, `io_threads` 8 |
| Coldness | smallest gap 9.14 GiB, above GAP_MIN of 6 GiB, so the filler was never written (`filler_bytes` 0 on every row); `disk`/`needed` ≥ 1.0013 on every timed row except the decode-only readers, whose byte read is untimed |
| Errors | 0 errors, 0 timeouts, 0 `settle_timeout` rows; `check_results.py hdd-4M` printed `OK 930 rows` |

`gate.py` filters rows on an exact label match, so `results.jsonl`'s smoke rows (45 rows
labelled `hdd-4M-smoke` and 45 labelled `hdd-4M-smoke-f39d133`) are not counted. Its header line
reads `930 rows`.

## Gate (D8)

2026-10-26 gates. 2018-06-13 is computed the same way and is reported only; it does not gate.
Every M is the median wall over 5 rounds.

| gate | what | 2026-10-26 ratio | limit | 2026-10-26 | 2018-06-13 ratio | 2018-06-13 |
|---|---|---|---|---|---|---|
| G1 | M(T256k, full, pa) / M(Z256k, full, pa) | 0.956 | 1.10 | PASS | 0.860 | PASS |
| G2 | M(T256k, cols3, pa) / M(Z256k, cols3, pa) | 0.688 | 1.10 | PASS | 0.793 | PASS |
| G3 | M(T256k, tickers10, pa) / M(Z256k, tickers10, pa) | 1.061 | 1.00 | **FAIL** | 1.011 | FAIL |
| G4 | M(TS256k, full, pa) / M(T256k, full, pa) | 1.065 | 1.10 | PASS | 0.967 | PASS |
| G5 full | \|M(T256k, full, pa) − M(T256k, full, cpp)\| / M(cpp) | 0.051 | 0.10 | PASS | 0.065 | PASS |
| G5 cols3 | the same for cols3 | 0.086 | 0.10 | PASS | 0.265 | FAIL |
| G5 ticker1 | the same for ticker1 | 0.052 | 0.10 | PASS | 0.032 | PASS |
| G5 tickers10 | the same for tickers10 | 0.053 | 0.10 | PASS | 0.116 | FAIL |
| G6 | Task 4: every comparison equal | 24/24 equal | | PASS | 24/24 equal | PASS |
| G7 | Task 3: size(T256k) ≤ 1.01 × size(T256k_rs) | 1.002628 | 1.01 | PASS | 1.001983 | PASS |

`gate.py` printed `GATE 2026-10-26 G1-G5 FAIL` and
`GATE 2018-06-13 (reported, not gating) G1-G5 FAIL`. G6 and G7 pass, so the overall verdict is
**FAIL** on G3 alone.

### The D9 figures that bear on each gate

- **G3 (fails).** Forked pyarrow on T256k reads fewer bytes and uses less CPU than stock pyarrow
  on Z256k, yet its wall time is higher:

  | 2026-10-26 tickers10 | wall s | cpu s | disk MB | needed MB | amp |
  |---|---|---|---|---|---|
  | Z256k pa | 0.584 | 0.947 | 184.5 | 61.3 | 3.013 |
  | T256k pa | 0.620 | 0.831 | 172.0 | 52.2 | 3.294 |
  | TS256k pa | 0.588 | 0.584 | 155.2 | 37.3 | 4.165 |
  | Z256k cpp | 0.675 | 1.076 | 184.5 | 61.3 | 3.013 |
  | T256k cpp | 0.655 | 1.073 | 172.0 | 52.2 | 3.294 |

  Through the C++ tool, T256k
  beats Z256k (0.655 s against 0.675 s). Through Python, stock pyarrow on Z256k is faster than the
  C++ tool on the same file (0.584 s against 0.675 s). The per-round walls behind G3, in
  rounds 0–4 as `cold-hdd-4M.log`'s rows give them, overlap:

  | 2026-10-26 tickers10 pa | round 0 | 1 | 2 | 3 | 4 |
  |---|---|---|---|---|---|
  | Z256k | 0.586 | 0.611 | 0.584 | 0.568 | 0.584 |
  | T256k | 0.578 | 0.645 | 0.590 | 0.620 | 0.626 |

  The gap between the medians is 36 ms. The range for Z256k is 0.568–0.611 s and for T256k
  0.578–0.645 s. The gate is computed on medians, and on medians it fails. On 2018-06-13, G3 is
  1.011 (T256k 0.465 s, Z256k 0.460 s).
- **G1, G2 (pass).** On full, T256k needs 1373.4 MB and Z256k 1608.5 MB. Decode-only time
  (`pa_dec`) is 0.825 s for T256k and 0.946 s for Z256k. On cols3, T256k's disk bytes are
  1673.5 MB and Z256k's 2810.2 MB (amp 3.025 against 4.245).
- **G4 (passes).** See the next section.
- **G5 (passes on 2026-10-26; fails on 2018-06-13 for cols3 and tickers10, which does not gate).**
  2026-10-26 cols3 is the closest, at 0.086: pa takes 1.738 s and reads 1673.5 MB from disk, cpp
  takes 1.902 s and reads 1975.5 MB. On 2018-06-13, cols3 pa takes 0.479 s and reads 436.2 MB,
  cpp takes 0.378 s and reads 373.3 MB. Decode-only time is 0.073 s (`pa_dec`) against 0.070 s
  (`cpp_dec`), so the difference is in I/O, not in decoding. 2018-06-13 tickers10: pa 0.465 s,
  cpp 0.527 s, with the same disk bytes (155.2 MB).

## TS256k against T256k: does the Rust reader's 2.4× persist?

No. The tparquet Rust reader read TS256k full in 2.35× the time of T256k (4.04 s against 1.72 s,
`docs/ETL-TRADE-STORE-FIXES.md`; the plan rounds it to 2.4×). On 2026-10-26 the Arrow C++ readers
show:

| full, 2026-10-26 | T256k wall s | TS256k wall s | TS/T |
|---|---|---|---|
| pa (G4) | 1.558 | 1.659 | 1.065 |
| cpp | 1.482 | 1.628 | 1.099 |
| pa_dec (decode only) | 0.825 | 1.015 | 1.230 |
| cpp_dec (decode only) | 0.684 | 0.885 | 1.294 |

Some slowdown remains in decoding: decode-only is 23–29% slower on TS256k, with about the same CPU
(`pa_dec` 18.724 s against 19.610 s). Under cold I/O, the end-to-end slowdown shrinks to 6–10%.
On 2018-06-13, G4 is 0.967.

## Task 3: gate file sizes and writer parity

From `write_gate_files.<day>.log` (`SIZE`, `PARITY` lines):

| day | Z256k | T256k_rs | T256k | TS256k | PARITY |
|---|---|---|---|---|---|
| 2026-10-26 | 1,608,470,333 | 1,369,841,813 | 1,373,441,547 | 1,372,589,313 | ratio=1.002628 PASS |
| 2018-06-13 | 479,083,503 | 359,046,659 | 359,758,628 | 359,401,082 | ratio=1.001983 PASS |

The codec maps (`CODEC_MAP` lines) differ by day. On 2026-10-26, `exchange` is PCODEC and `trf`
is ZSTD. On 2018-06-13, `exchange` is ZSTD and `trf` is PCODEC. On both days, `sip_timestamp`,
`sequence_number`, `participant_timestamp`, `trf_timestamp`, `price_e6`, `size_e6`,
`condition_tte_reason` and `condition_trade_detail` are PCODEC, and the other columns are ZSTD.

## Task 4: three-way correctness

From `check_gate.<day>.log`:
- `SUMMARY 2026-10-26 comparisons=24 expected=24 equal=24 PASS`
- `SUMMARY 2018-06-13 comparisons=24 expected=24 equal=24 PASS`

Each log ends `DONE rc=0`. The comparisons cover stock pyarrow on Z256k, forked pyarrow on T256k
and TS256k, and `tpq_query` on T256k, TS256k and Z256k. Each was compared against E for full,
cols3, ticker1 and tickers10. E is ETL's transform of the Massive CSV, with the timestamp offsets
of D3a. The row counts match the CSVs' data lines (`make_reference.<day>.log`: 116,597,573 and
35,710,933).

## Notes on the measurements

- **Read amplification comes from `disk` (`/proc/diskstats`), not from `read_bytes`.** On ZFS,
  `/proc/self/io` `read_bytes` does not measure the bytes read from disk. In this run it is about
  2× `disk` for ticker1 and tickers10, and 1.08–1.9× `disk` for cols3. The `read MB` column is
  reported but does not enter any ratio. It reads 0 for `pa_dec` and `cpp_dec`, whose byte read is
  untimed.
- `pa_mem`, `pa_dec` and `cpp_dec` read the whole file, so on cols3 their disk bytes equal the
  file's size (amp ≈ 2.4–2.8).
- Known limitations of the harness, none of which affected this run:
  1. If `run_bench.sh` is started from a cwd under `/bench/hdd`, its startup guard correctly
     refuses to run, but the message does not say that the cause is the run's own cwd.
  2. A missing readset file does not stop `run_bench.sh`. A `stat` failure inside `$((...))`
     abandons the copy loop under `set -e`. The run then fails later in `readbench.py` on an
     empty COPIES, after writing a 6 GiB filler for nothing.
- To stop a run cleanly: `systemctl --user stop 'membound-run_bench.sh-*'`.

## D9 diagnosis, both days

This is `gate.py hdd-4M`'s table as printed. MB = 1e6 bytes. `amp` = median disk ÷ needed, where
needed is the compressed bytes of the column chunks the query needs (from the footer). `dec s` is
M(pa_dec) for the pa readers and M(cpp_dec) for the cpp readers. `io share` = 1 − M(dec) ÷
M(reader).

| day | fmt | query | reader | n | wall s | cpu s | disk MB | read MB | needed MB | amp | dec s | io share |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 2026-10-26 | Z256k | raw | os.read | 5 | 1.638 | 0.267 | 1610.6 | 2283.6 | 1608.5 | 1.001 | | |
| 2026-10-26 | Z256k | full | pa | 5 | 1.630 | 35.787 | 1619.0 | 1648.4 | 1608.5 | 1.007 | 0.946 | 0.420 |
| 2026-10-26 | Z256k | full | pa_nopb | 5 | 4.666 | 18.961 | 5888.9 | 11280.3 | 1608.5 | 3.661 | 0.946 | 0.797 |
| 2026-10-26 | Z256k | full | pa_coal | 5 | 1.773 | 35.085 | 1816.1 | 1994.0 | 1608.5 | 1.129 | 0.946 | 0.466 |
| 2026-10-26 | Z256k | full | pa_mem | 5 | 2.412 | 34.026 | 1610.6 | 1932.0 | 1608.5 | 1.001 | 0.946 | 0.608 |
| 2026-10-26 | Z256k | full | pa_dec | 5 | 0.946 | 33.162 | 1610.6 | 0.0 | 1608.5 | 1.001 | 0.946 | 0.000 |
| 2026-10-26 | Z256k | full | cpp | 5 | 1.880 | 20.029 | 1640.0 | 1678.6 | 1608.5 | 1.020 | 0.670 | 0.644 |
| 2026-10-26 | Z256k | full | cpp_nopb | 5 | 4.609 | 16.327 | 6144.7 | 11906.9 | 1608.5 | 3.820 | 0.670 | 0.855 |
| 2026-10-26 | Z256k | full | cpp_coal | 5 | 1.761 | 19.618 | 1791.0 | 1947.8 | 1608.5 | 1.113 | 0.670 | 0.620 |
| 2026-10-26 | Z256k | full | cpp_dec | 5 | 0.670 | 18.095 | 1610.6 | 0.0 | 1608.5 | 1.001 | 0.670 | 0.000 |
| 2026-10-26 | Z256k | cols3 | pa | 5 | 2.526 | 3.196 | 2810.2 | 3638.2 | 662.0 | 4.245 | 0.213 | 0.916 |
| 2026-10-26 | Z256k | cols3 | pa_nopb | 5 | 2.916 | 2.948 | 3250.7 | 5883.1 | 662.0 | 4.910 | 0.213 | 0.927 |
| 2026-10-26 | Z256k | cols3 | pa_coal | 5 | 1.606 | 4.248 | 1750.7 | 1895.8 | 662.0 | 2.644 | 0.213 | 0.867 |
| 2026-10-26 | Z256k | cols3 | pa_mem | 5 | 1.970 | 4.540 | 1610.6 | 2078.8 | 662.0 | 2.433 | 0.213 | 0.892 |
| 2026-10-26 | Z256k | cols3 | pa_dec | 5 | 0.213 | 3.618 | 1610.6 | 0.0 | 662.0 | 2.433 | 0.213 | 0.000 |
| 2026-10-26 | Z256k | cols3 | cpp | 5 | 1.881 | 4.159 | 1929.4 | 2254.0 | 662.0 | 2.914 | 0.227 | 0.879 |
| 2026-10-26 | Z256k | cols3 | cpp_nopb | 5 | 2.935 | 3.690 | 3145.7 | 5592.8 | 662.0 | 4.752 | 0.227 | 0.923 |
| 2026-10-26 | Z256k | cols3 | cpp_coal | 5 | 1.579 | 4.714 | 1728.1 | 1861.4 | 662.0 | 2.610 | 0.227 | 0.856 |
| 2026-10-26 | Z256k | cols3 | cpp_dec | 5 | 0.227 | 3.913 | 1610.6 | 0.0 | 662.0 | 2.433 | 0.227 | 0.000 |
| 2026-10-26 | Z256k | ticker1 | pa | 5 | 0.082 | 0.116 | 21.0 | 41.9 | 7.0 | 2.993 | | |
| 2026-10-26 | Z256k | ticker1 | pa_nopb | 5 | 0.151 | 0.111 | 67.1 | 134.2 | 7.0 | 9.579 | | |
| 2026-10-26 | Z256k | ticker1 | pa_coal | 5 | 0.109 | 0.132 | 29.4 | 58.7 | 7.0 | 4.191 | | |
| 2026-10-26 | Z256k | ticker1 | cpp | 5 | 0.090 | 0.119 | 21.0 | 41.9 | 7.0 | 2.993 | | |
| 2026-10-26 | Z256k | ticker1 | cpp_nopb | 5 | 0.189 | 0.109 | 71.3 | 142.6 | 7.0 | 10.178 | | |
| 2026-10-26 | Z256k | ticker1 | cpp_coal | 5 | 0.087 | 0.121 | 21.0 | 41.9 | 7.0 | 2.993 | | |
| 2026-10-26 | Z256k | tickers10 | pa | 5 | 0.584 | 0.947 | 184.5 | 364.9 | 61.3 | 3.013 | | |
| 2026-10-26 | Z256k | tickers10 | pa_nopb | 5 | 0.898 | 0.808 | 474.0 | 947.9 | 61.3 | 7.738 | | |
| 2026-10-26 | Z256k | tickers10 | pa_coal | 5 | 0.695 | 1.168 | 268.4 | 536.9 | 61.3 | 4.383 | | |
| 2026-10-26 | Z256k | tickers10 | cpp | 5 | 0.675 | 1.076 | 184.5 | 365.7 | 61.3 | 3.013 | | |
| 2026-10-26 | Z256k | tickers10 | cpp_nopb | 5 | 0.975 | 1.022 | 570.4 | 1140.9 | 61.3 | 9.313 | | |
| 2026-10-26 | Z256k | tickers10 | cpp_coal | 5 | 0.688 | 1.074 | 184.5 | 369.1 | 61.3 | 3.013 | | |
| 2026-10-26 | T256k | raw | os.read | 5 | 1.403 | 0.226 | 1375.7 | 1763.4 | 1373.4 | 1.002 | | |
| 2026-10-26 | T256k | full | pa | 5 | 1.558 | 20.292 | 1438.6 | 1495.7 | 1373.4 | 1.047 | 0.825 | 0.471 |
| 2026-10-26 | T256k | full | pa_nopb | 5 | 4.077 | 16.925 | 5029.0 | 9747.7 | 1373.4 | 3.662 | 0.825 | 0.798 |
| 2026-10-26 | T256k | full | pa_coal | 5 | 1.601 | 19.977 | 1564.5 | 1721.3 | 1373.4 | 1.139 | 0.825 | 0.485 |
| 2026-10-26 | T256k | full | pa_mem | 5 | 2.040 | 19.388 | 1375.7 | 1693.8 | 1373.4 | 1.002 | 0.825 | 0.596 |
| 2026-10-26 | T256k | full | pa_dec | 5 | 0.825 | 18.724 | 1375.7 | 0.0 | 1373.4 | 1.002 | 0.825 | 0.000 |
| 2026-10-26 | T256k | full | cpp | 5 | 1.482 | 20.349 | 1392.5 | 1427.7 | 1373.4 | 1.014 | 0.684 | 0.538 |
| 2026-10-26 | T256k | full | cpp_nopb | 5 | 3.911 | 16.732 | 5029.0 | 9746.8 | 1373.4 | 3.662 | 0.684 | 0.825 |
| 2026-10-26 | T256k | full | cpp_coal | 5 | 1.541 | 20.061 | 1556.1 | 1705.4 | 1373.4 | 1.133 | 0.684 | 0.556 |
| 2026-10-26 | T256k | full | cpp_dec | 5 | 0.684 | 18.731 | 1375.7 | 0.0 | 1373.4 | 1.002 | 0.684 | 0.000 |
| 2026-10-26 | T256k | cols3 | pa | 5 | 1.738 | 4.225 | 1673.5 | 1968.8 | 553.2 | 3.025 | 0.242 | 0.861 |
| 2026-10-26 | T256k | cols3 | pa_nopb | 5 | 2.650 | 3.800 | 2944.4 | 5498.0 | 553.2 | 5.323 | 0.242 | 0.909 |
| 2026-10-26 | T256k | cols3 | pa_coal | 5 | 1.432 | 4.906 | 1522.5 | 1675.2 | 553.2 | 2.752 | 0.242 | 0.831 |
| 2026-10-26 | T256k | cols3 | pa_mem | 5 | 1.599 | 4.902 | 1375.7 | 1630.8 | 553.2 | 2.487 | 0.242 | 0.849 |
| 2026-10-26 | T256k | cols3 | pa_dec | 5 | 0.242 | 4.066 | 1375.7 | 0.0 | 553.2 | 2.487 | 0.242 | 0.000 |
| 2026-10-26 | T256k | cols3 | cpp | 5 | 1.902 | 4.182 | 1975.5 | 2354.7 | 553.2 | 3.571 | 0.230 | 0.879 |
| 2026-10-26 | T256k | cols3 | cpp_nopb | 5 | 2.539 | 3.761 | 2915.1 | 5374.7 | 553.2 | 5.270 | 0.230 | 0.909 |
| 2026-10-26 | T256k | cols3 | cpp_coal | 5 | 1.394 | 4.885 | 1530.9 | 1658.4 | 553.2 | 2.768 | 0.230 | 0.835 |
| 2026-10-26 | T256k | cols3 | cpp_dec | 5 | 0.230 | 4.009 | 1375.7 | 0.0 | 553.2 | 2.487 | 0.230 | 0.000 |
| 2026-10-26 | T256k | ticker1 | pa | 5 | 0.087 | 0.113 | 16.8 | 33.6 | 5.9 | 2.821 | | |
| 2026-10-26 | T256k | ticker1 | pa_nopb | 5 | 0.094 | 0.106 | 25.2 | 50.3 | 5.9 | 4.232 | | |
| 2026-10-26 | T256k | ticker1 | pa_coal | 5 | 0.117 | 0.127 | 25.2 | 50.3 | 5.9 | 4.232 | | |
| 2026-10-26 | T256k | ticker1 | cpp | 5 | 0.092 | 0.114 | 16.8 | 33.6 | 5.9 | 2.821 | | |
| 2026-10-26 | T256k | ticker1 | cpp_nopb | 5 | 0.130 | 0.112 | 96.5 | 192.9 | 5.9 | 16.221 | | |
| 2026-10-26 | T256k | ticker1 | cpp_coal | 5 | 0.082 | 0.119 | 16.8 | 33.6 | 5.9 | 2.821 | | |
| 2026-10-26 | T256k | tickers10 | pa | 5 | 0.620 | 0.831 | 172.0 | 342.3 | 52.2 | 3.294 | | |
| 2026-10-26 | T256k | tickers10 | pa_nopb | 5 | 0.935 | 0.799 | 608.2 | 1216.3 | 52.2 | 11.648 | | |
| 2026-10-26 | T256k | tickers10 | pa_coal | 5 | 0.727 | 0.912 | 255.9 | 511.7 | 52.2 | 4.900 | | |
| 2026-10-26 | T256k | tickers10 | cpp | 5 | 0.655 | 1.073 | 172.0 | 342.3 | 52.2 | 3.294 | | |
| 2026-10-26 | T256k | tickers10 | cpp_nopb | 5 | 0.965 | 1.049 | 616.6 | 1233.1 | 52.2 | 11.809 | | |
| 2026-10-26 | T256k | tickers10 | cpp_coal | 5 | 0.666 | 1.058 | 172.0 | 343.9 | 52.2 | 3.294 | | |
| 2026-10-26 | TS256k | raw | os.read | 5 | 1.367 | 0.222 | 1375.7 | 1661.0 | 1372.6 | 1.002 | | |
| 2026-10-26 | TS256k | full | pa | 5 | 1.659 | 20.765 | 1468.0 | 1544.4 | 1372.6 | 1.070 | 1.015 | 0.388 |
| 2026-10-26 | TS256k | full | pa_nopb | 5 | 4.346 | 17.297 | 5339.4 | 10324.8 | 1372.6 | 3.890 | 1.015 | 0.766 |
| 2026-10-26 | TS256k | full | pa_coal | 5 | 1.698 | 21.100 | 1568.7 | 1723.9 | 1372.6 | 1.143 | 1.015 | 0.402 |
| 2026-10-26 | TS256k | full | pa_mem | 5 | 2.257 | 20.370 | 1375.7 | 1645.1 | 1372.6 | 1.002 | 1.015 | 0.550 |
| 2026-10-26 | TS256k | full | pa_dec | 5 | 1.015 | 19.610 | 1375.7 | 0.0 | 1372.6 | 1.002 | 1.015 | 0.000 |
| 2026-10-26 | TS256k | full | cpp | 5 | 1.628 | 20.999 | 1426.1 | 1481.4 | 1372.6 | 1.039 | 0.885 | 0.456 |
| 2026-10-26 | TS256k | full | cpp_nopb | 5 | 4.120 | 17.327 | 5259.7 | 10244.3 | 1372.6 | 3.832 | 0.885 | 0.785 |
| 2026-10-26 | TS256k | full | cpp_coal | 5 | 1.661 | 20.930 | 1505.8 | 1660.1 | 1372.6 | 1.097 | 0.885 | 0.468 |
| 2026-10-26 | TS256k | full | cpp_dec | 5 | 0.885 | 19.497 | 1375.7 | 0.0 | 1372.6 | 1.002 | 0.885 | 0.000 |
| 2026-10-26 | TS256k | cols3 | pa | 5 | 1.703 | 4.100 | 1786.8 | 2108.9 | 552.6 | 3.233 | 0.284 | 0.833 |
| 2026-10-26 | TS256k | cols3 | pa_nopb | 5 | 2.353 | 3.787 | 2768.2 | 5061.0 | 552.6 | 5.009 | 0.284 | 0.879 |
| 2026-10-26 | TS256k | cols3 | pa_coal | 5 | 1.441 | 4.714 | 1522.5 | 1663.4 | 552.6 | 2.755 | 0.284 | 0.803 |
| 2026-10-26 | TS256k | cols3 | pa_mem | 5 | 1.664 | 4.641 | 1375.7 | 1630.0 | 552.6 | 2.489 | 0.284 | 0.829 |
| 2026-10-26 | TS256k | cols3 | pa_dec | 5 | 0.284 | 3.983 | 1375.7 | 0.0 | 552.6 | 2.489 | 0.284 | 0.000 |
| 2026-10-26 | TS256k | cols3 | cpp | 5 | 1.767 | 4.104 | 1858.1 | 2233.9 | 552.6 | 3.362 | 0.288 | 0.837 |
| 2026-10-26 | TS256k | cols3 | cpp_nopb | 5 | 2.578 | 3.780 | 2831.2 | 5180.9 | 552.6 | 5.123 | 0.288 | 0.888 |
| 2026-10-26 | TS256k | cols3 | cpp_coal | 5 | 1.416 | 4.809 | 1472.2 | 1615.6 | 552.6 | 2.664 | 0.288 | 0.796 |
| 2026-10-26 | TS256k | cols3 | cpp_dec | 5 | 0.288 | 4.023 | 1375.7 | 0.0 | 552.6 | 2.489 | 0.288 | 0.000 |
| 2026-10-26 | TS256k | ticker1 | pa | 5 | 0.079 | 0.066 | 12.6 | 25.2 | 2.9 | 4.315 | | |
| 2026-10-26 | TS256k | ticker1 | pa_nopb | 5 | 0.118 | 0.070 | 92.3 | 184.5 | 2.9 | 31.647 | | |
| 2026-10-26 | TS256k | ticker1 | pa_coal | 5 | 0.094 | 0.077 | 21.0 | 41.9 | 2.9 | 7.192 | | |
| 2026-10-26 | TS256k | ticker1 | cpp | 5 | 0.069 | 0.066 | 12.6 | 25.2 | 2.9 | 4.315 | | |
| 2026-10-26 | TS256k | ticker1 | cpp_nopb | 5 | 0.112 | 0.072 | 92.3 | 184.5 | 2.9 | 31.647 | | |
| 2026-10-26 | TS256k | ticker1 | cpp_coal | 5 | 0.068 | 0.066 | 12.6 | 25.2 | 2.9 | 4.315 | | |
| 2026-10-26 | TS256k | tickers10 | pa | 5 | 0.588 | 0.584 | 155.2 | 310.4 | 37.3 | 4.165 | | |
| 2026-10-26 | TS256k | tickers10 | pa_nopb | 5 | 0.857 | 0.620 | 591.4 | 1182.8 | 37.3 | 15.870 | | |
| 2026-10-26 | TS256k | tickers10 | pa_coal | 5 | 0.681 | 0.668 | 239.1 | 478.2 | 37.3 | 6.416 | | |
| 2026-10-26 | TS256k | tickers10 | cpp | 5 | 0.659 | 0.817 | 155.2 | 310.4 | 37.3 | 4.165 | | |
| 2026-10-26 | TS256k | tickers10 | cpp_nopb | 5 | 0.912 | 0.825 | 591.4 | 1182.8 | 37.3 | 15.870 | | |
| 2026-10-26 | TS256k | tickers10 | cpp_coal | 5 | 0.641 | 0.803 | 155.2 | 310.4 | 37.3 | 4.165 | | |
| 2018-06-13 | Z256k | raw | os.read | 5 | 0.525 | 0.092 | 482.3 | 596.4 | 479.1 | 1.007 | | |
| 2018-06-13 | Z256k | full | pa | 5 | 0.549 | 11.197 | 490.7 | 520.9 | 479.1 | 1.024 | 0.257 | 0.531 |
| 2018-06-13 | Z256k | full | pa_nopb | 5 | 1.418 | 5.878 | 1782.6 | 3467.0 | 479.1 | 3.721 | 0.257 | 0.818 |
| 2018-06-13 | Z256k | full | pa_coal | 5 | 0.762 | 10.453 | 625.0 | 764.2 | 479.1 | 1.304 | 0.257 | 0.662 |
| 2018-06-13 | Z256k | full | pa_mem | 5 | 0.802 | 10.606 | 482.3 | 622.4 | 479.1 | 1.007 | 0.257 | 0.679 |
| 2018-06-13 | Z256k | full | pa_dec | 5 | 0.257 | 10.467 | 482.3 | 0.0 | 479.1 | 1.007 | 0.257 | 0.000 |
| 2018-06-13 | Z256k | full | cpp | 5 | 0.590 | 6.240 | 490.7 | 520.9 | 479.1 | 1.024 | 0.212 | 0.640 |
| 2018-06-13 | Z256k | full | cpp_nopb | 5 | 1.316 | 4.914 | 1396.7 | 2690.3 | 479.1 | 2.915 | 0.212 | 0.839 |
| 2018-06-13 | Z256k | full | cpp_coal | 5 | 0.690 | 5.886 | 616.6 | 757.5 | 479.1 | 1.287 | 0.212 | 0.693 |
| 2018-06-13 | Z256k | full | cpp_dec | 5 | 0.212 | 5.516 | 482.3 | 0.0 | 479.1 | 1.007 | 0.212 | 0.000 |
| 2018-06-13 | Z256k | cols3 | pa | 5 | 0.604 | 0.848 | 583.0 | 705.5 | 169.8 | 3.434 | 0.072 | 0.881 |
| 2018-06-13 | Z256k | cols3 | pa_nopb | 5 | 0.808 | 0.876 | 906.0 | 1645.1 | 169.8 | 5.336 | 0.072 | 0.911 |
| 2018-06-13 | Z256k | cols3 | pa_coal | 5 | 0.563 | 1.234 | 607.3 | 723.1 | 169.8 | 3.577 | 0.072 | 0.872 |
| 2018-06-13 | Z256k | cols3 | pa_mem | 5 | 0.600 | 1.326 | 482.3 | 620.8 | 169.8 | 2.841 | 0.072 | 0.880 |
| 2018-06-13 | Z256k | cols3 | pa_dec | 5 | 0.072 | 1.119 | 482.3 | 0.0 | 169.8 | 2.841 | 0.072 | 0.000 |
| 2018-06-13 | Z256k | cols3 | cpp | 5 | 0.531 | 1.115 | 516.0 | 568.7 | 169.8 | 3.039 | 0.072 | 0.864 |
| 2018-06-13 | Z256k | cols3 | cpp_nopb | 5 | 0.848 | 1.124 | 847.2 | 1523.4 | 169.8 | 4.990 | 0.072 | 0.915 |
| 2018-06-13 | Z256k | cols3 | cpp_coal | 5 | 0.555 | 1.409 | 570.4 | 683.7 | 169.8 | 3.360 | 0.072 | 0.870 |
| 2018-06-13 | Z256k | cols3 | cpp_dec | 5 | 0.072 | 1.148 | 482.3 | 0.0 | 169.8 | 2.841 | 0.072 | 0.000 |
| 2018-06-13 | Z256k | ticker1 | pa | 5 | 0.070 | 0.059 | 16.8 | 33.6 | 3.6 | 4.620 | | |
| 2018-06-13 | Z256k | ticker1 | pa_nopb | 5 | 0.089 | 0.063 | 25.2 | 50.3 | 3.6 | 6.931 | | |
| 2018-06-13 | Z256k | ticker1 | pa_coal | 5 | 0.094 | 0.061 | 25.2 | 50.3 | 3.6 | 6.931 | | |
| 2018-06-13 | Z256k | ticker1 | cpp | 5 | 0.078 | 0.056 | 16.8 | 33.6 | 3.6 | 4.620 | | |
| 2018-06-13 | Z256k | ticker1 | cpp_nopb | 5 | 0.090 | 0.058 | 25.2 | 50.3 | 3.6 | 6.931 | | |
| 2018-06-13 | Z256k | ticker1 | cpp_coal | 5 | 0.069 | 0.057 | 16.8 | 33.6 | 3.6 | 4.620 | | |
| 2018-06-13 | Z256k | tickers10 | pa | 5 | 0.460 | 0.602 | 187.1 | 374.1 | 45.9 | 4.076 | | |
| 2018-06-13 | Z256k | tickers10 | pa_nopb | 5 | 0.723 | 0.543 | 346.4 | 696.3 | 45.9 | 7.549 | | |
| 2018-06-13 | Z256k | tickers10 | pa_coal | 5 | 0.560 | 0.650 | 272.6 | 545.3 | 45.9 | 5.940 | | |
| 2018-06-13 | Z256k | tickers10 | cpp | 5 | 0.536 | 0.753 | 180.4 | 359.0 | 45.9 | 3.930 | | |
| 2018-06-13 | Z256k | tickers10 | cpp_nopb | 5 | 0.786 | 0.744 | 417.8 | 838.9 | 45.9 | 9.102 | | |
| 2018-06-13 | Z256k | tickers10 | cpp_coal | 5 | 0.541 | 0.739 | 188.7 | 377.5 | 45.9 | 4.113 | | |
| 2018-06-13 | T256k | raw | os.read | 5 | 0.419 | 0.071 | 360.7 | 477.3 | 359.8 | 1.003 | | |
| 2018-06-13 | T256k | full | pa | 5 | 0.472 | 6.372 | 369.1 | 395.1 | 359.8 | 1.026 | 0.240 | 0.492 |
| 2018-06-13 | T256k | full | pa_nopb | 5 | 1.450 | 5.269 | 1883.2 | 3735.5 | 359.8 | 5.235 | 0.240 | 0.835 |
| 2018-06-13 | T256k | full | pa_coal | 5 | 0.602 | 6.053 | 457.2 | 592.2 | 359.8 | 1.271 | 0.240 | 0.601 |
| 2018-06-13 | T256k | full | pa_mem | 5 | 0.631 | 5.986 | 360.7 | 499.2 | 359.8 | 1.003 | 0.240 | 0.620 |
| 2018-06-13 | T256k | full | pa_dec | 5 | 0.240 | 5.734 | 360.7 | 0.0 | 359.8 | 1.003 | 0.240 | 0.000 |
| 2018-06-13 | T256k | full | cpp | 5 | 0.443 | 6.397 | 369.1 | 395.1 | 359.8 | 1.026 | 0.208 | 0.530 |
| 2018-06-13 | T256k | full | cpp_nopb | 5 | 1.380 | 5.385 | 1614.8 | 3177.6 | 359.8 | 4.489 | 0.208 | 0.849 |
| 2018-06-13 | T256k | full | cpp_coal | 5 | 0.573 | 6.046 | 444.6 | 570.4 | 359.8 | 1.236 | 0.208 | 0.637 |
| 2018-06-13 | T256k | full | cpp_dec | 5 | 0.208 | 5.777 | 360.7 | 0.0 | 359.8 | 1.003 | 0.208 | 0.000 |
| 2018-06-13 | T256k | cols3 | pa | 5 | 0.479 | 1.176 | 436.2 | 529.3 | 126.7 | 3.443 | 0.073 | 0.848 |
| 2018-06-13 | T256k | cols3 | pa_nopb | 5 | 0.736 | 1.120 | 771.8 | 1457.1 | 126.7 | 6.092 | 0.073 | 0.901 |
| 2018-06-13 | T256k | cols3 | pa_coal | 5 | 0.463 | 1.441 | 444.6 | 561.2 | 126.7 | 3.509 | 0.073 | 0.843 |
| 2018-06-13 | T256k | cols3 | pa_mem | 5 | 0.517 | 1.347 | 360.7 | 501.7 | 126.7 | 2.847 | 0.073 | 0.859 |
| 2018-06-13 | T256k | cols3 | pa_dec | 5 | 0.073 | 1.196 | 360.7 | 0.0 | 126.7 | 2.847 | 0.073 | 0.000 |
| 2018-06-13 | T256k | cols3 | cpp | 5 | 0.378 | 1.114 | 373.3 | 403.5 | 126.7 | 2.946 | 0.070 | 0.816 |
| 2018-06-13 | T256k | cols3 | cpp_nopb | 5 | 0.735 | 1.113 | 801.1 | 1541.8 | 126.7 | 6.323 | 0.070 | 0.905 |
| 2018-06-13 | T256k | cols3 | cpp_coal | 5 | 0.469 | 1.366 | 444.6 | 557.0 | 126.7 | 3.509 | 0.070 | 0.852 |
| 2018-06-13 | T256k | cols3 | cpp_dec | 5 | 0.070 | 1.164 | 360.7 | 0.0 | 126.7 | 2.847 | 0.070 | 0.000 |
| 2018-06-13 | T256k | ticker1 | pa | 5 | 0.067 | 0.056 | 12.6 | 25.2 | 2.7 | 4.700 | | |
| 2018-06-13 | T256k | ticker1 | pa_nopb | 5 | 0.111 | 0.062 | 92.3 | 184.5 | 2.7 | 34.465 | | |
| 2018-06-13 | T256k | ticker1 | pa_coal | 5 | 0.072 | 0.061 | 21.0 | 41.9 | 2.7 | 7.833 | | |
| 2018-06-13 | T256k | ticker1 | cpp | 5 | 0.070 | 0.057 | 12.6 | 25.2 | 2.7 | 4.700 | | |
| 2018-06-13 | T256k | ticker1 | cpp_nopb | 5 | 0.109 | 0.063 | 92.3 | 184.5 | 2.7 | 34.465 | | |
| 2018-06-13 | T256k | ticker1 | cpp_coal | 5 | 0.068 | 0.057 | 12.6 | 25.2 | 2.7 | 4.700 | | |
| 2018-06-13 | T256k | tickers10 | pa | 5 | 0.465 | 0.526 | 155.2 | 310.4 | 35.0 | 4.437 | | |
| 2018-06-13 | T256k | tickers10 | pa_nopb | 5 | 0.746 | 0.536 | 570.4 | 1140.9 | 35.0 | 16.309 | | |
| 2018-06-13 | T256k | tickers10 | pa_coal | 5 | 0.519 | 0.563 | 239.1 | 478.2 | 35.0 | 6.835 | | |
| 2018-06-13 | T256k | tickers10 | cpp | 5 | 0.527 | 0.739 | 155.2 | 310.4 | 35.0 | 4.437 | | |
| 2018-06-13 | T256k | tickers10 | cpp_nopb | 5 | 0.818 | 0.746 | 629.1 | 1258.3 | 35.0 | 17.988 | | |
| 2018-06-13 | T256k | tickers10 | cpp_coal | 5 | 0.500 | 0.741 | 155.2 | 310.4 | 35.0 | 4.437 | | |
| 2018-06-13 | TS256k | raw | os.read | 5 | 0.446 | 0.071 | 360.7 | 474.0 | 359.4 | 1.004 | | |
| 2018-06-13 | TS256k | full | pa | 5 | 0.457 | 6.283 | 369.1 | 395.1 | 359.4 | 1.027 | 0.247 | 0.459 |
| 2018-06-13 | TS256k | full | pa_nopb | 5 | 1.122 | 5.307 | 1308.6 | 2566.1 | 359.4 | 3.641 | 0.247 | 0.780 |
| 2018-06-13 | TS256k | full | pa_coal | 5 | 0.612 | 6.250 | 453.0 | 590.6 | 359.4 | 1.260 | 0.247 | 0.596 |
| 2018-06-13 | TS256k | full | pa_mem | 5 | 0.656 | 6.173 | 360.7 | 494.1 | 359.4 | 1.004 | 0.247 | 0.624 |
| 2018-06-13 | TS256k | full | pa_dec | 5 | 0.247 | 6.018 | 360.7 | 0.0 | 359.4 | 1.004 | 0.247 | 0.000 |
| 2018-06-13 | TS256k | full | cpp | 5 | 0.548 | 6.425 | 369.1 | 395.1 | 359.4 | 1.027 | 0.211 | 0.616 |
| 2018-06-13 | TS256k | full | cpp_nopb | 5 | 1.195 | 5.415 | 1560.3 | 3041.7 | 359.4 | 4.341 | 0.211 | 0.824 |
| 2018-06-13 | TS256k | full | cpp_coal | 5 | 0.613 | 6.282 | 453.0 | 589.7 | 359.4 | 1.260 | 0.211 | 0.656 |
| 2018-06-13 | TS256k | full | cpp_dec | 5 | 0.211 | 6.005 | 360.7 | 0.0 | 359.4 | 1.004 | 0.211 | 0.000 |
| 2018-06-13 | TS256k | cols3 | pa | 5 | 0.547 | 1.185 | 444.6 | 546.1 | 126.7 | 3.508 | 0.074 | 0.866 |
| 2018-06-13 | TS256k | cols3 | pa_nopb | 5 | 0.740 | 1.154 | 805.3 | 1546.9 | 126.7 | 6.354 | 0.074 | 0.901 |
| 2018-06-13 | TS256k | cols3 | pa_coal | 5 | 0.474 | 1.432 | 461.4 | 583.8 | 126.7 | 3.640 | 0.074 | 0.845 |
| 2018-06-13 | TS256k | cols3 | pa_mem | 5 | 0.524 | 1.369 | 360.7 | 501.7 | 126.7 | 2.846 | 0.074 | 0.860 |
| 2018-06-13 | TS256k | cols3 | pa_dec | 5 | 0.074 | 1.214 | 360.7 | 0.0 | 126.7 | 2.846 | 0.074 | 0.000 |
| 2018-06-13 | TS256k | cols3 | cpp | 5 | 0.474 | 1.217 | 444.6 | 546.1 | 126.7 | 3.508 | 0.071 | 0.851 |
| 2018-06-13 | TS256k | cols3 | cpp_nopb | 5 | 0.758 | 1.134 | 843.1 | 1603.1 | 126.7 | 6.652 | 0.071 | 0.907 |
| 2018-06-13 | TS256k | cols3 | cpp_coal | 5 | 0.469 | 1.377 | 453.0 | 565.4 | 126.7 | 3.574 | 0.071 | 0.849 |
| 2018-06-13 | TS256k | cols3 | cpp_dec | 5 | 0.071 | 1.188 | 360.7 | 0.0 | 126.7 | 2.846 | 0.071 | 0.000 |
| 2018-06-13 | TS256k | ticker1 | pa | 5 | 0.072 | 0.056 | 16.8 | 33.6 | 2.7 | 6.189 | | |
| 2018-06-13 | TS256k | ticker1 | pa_nopb | 5 | 0.103 | 0.056 | 50.3 | 100.7 | 2.7 | 18.566 | | |
| 2018-06-13 | TS256k | ticker1 | pa_coal | 5 | 0.081 | 0.060 | 25.2 | 50.3 | 2.7 | 9.283 | | |
| 2018-06-13 | TS256k | ticker1 | cpp | 5 | 0.077 | 0.055 | 16.8 | 33.6 | 2.7 | 6.189 | | |
| 2018-06-13 | TS256k | ticker1 | cpp_nopb | 5 | 0.099 | 0.058 | 50.3 | 100.7 | 2.7 | 18.566 | | |
| 2018-06-13 | TS256k | ticker1 | cpp_coal | 5 | 0.074 | 0.056 | 16.8 | 33.6 | 2.7 | 6.189 | | |
| 2018-06-13 | TS256k | tickers10 | pa | 5 | 0.433 | 0.370 | 142.6 | 285.2 | 24.2 | 5.895 | | |
| 2018-06-13 | TS256k | tickers10 | pa_nopb | 5 | 0.752 | 0.427 | 650.1 | 1300.2 | 24.2 | 26.874 | | |
| 2018-06-13 | TS256k | tickers10 | pa_coal | 5 | 0.522 | 0.402 | 226.5 | 453.0 | 24.2 | 9.363 | | |
| 2018-06-13 | TS256k | tickers10 | cpp | 5 | 0.480 | 0.554 | 142.6 | 285.2 | 24.2 | 5.895 | | |
| 2018-06-13 | TS256k | tickers10 | cpp_nopb | 5 | 0.798 | 0.598 | 650.1 | 1300.2 | 24.2 | 26.874 | | |
| 2018-06-13 | TS256k | tickers10 | cpp_coal | 5 | 0.487 | 0.549 | 146.8 | 293.6 | 24.2 | 6.068 | | |

## Second run: 2026-12-01, build `586c4fb` (fortify off, mimalloc)

The first run above stays as it was. This run repeats it on the build that turns Ubuntu GCC's
`_FORTIFY_SOURCE=3` off and builds mimalloc into the wheel as its default allocator (`586c4fb`,
`docs/ETL-TRADE-STORE-FIXES.md`). Every gate figure comes from `gate.py hdd-4M-586c4fb` (also
written to `~/tmp/tparq-bench/gate/gate-hdd-4M-586c4fb.md`). The follow-up measurements' scripts,
logs and JSON lines are in the repo's `tmp/gate-followup-2026-12-01/` (gitignored); their medians
are computed from those files.

**Verdict: FAIL**, on G5 tickers10 alone among the 2026-10-26 gates (0.113, limit 0.10). G3
passes (0.990). On cold tickers10 reads `tpq_query` is 3–14% slower than pyarrow; warm it is as
fast (below). On 2018-06-13, which does not gate, G4 now fails (1.103; first run 0.967).

### Setup (what differs from the first run)

| | |
|---|---|
| Date of the cold run | 2026-12-01, 13:11:48 (`cold-hdd-4M-586c4fb.log`, line 3) to 14:23:53 (the log file's modification time) |
| Commit | `3dc3c6f` (branch `arrow-fork-pyarrow`); the wheel and `tpq_query` built from `586c4fb`'s build scripts, `tpq_query` linking the python variant's Arrow libraries |
| Rounds | REPS=5; 930 rows, label `hdd-4M-586c4fb` |
| Copies | 6 of 2026-10-26, 18 of 2018-06-13 (`cold-hdd-4M-586c4fb.log`, line 3) |
| Threads | every row: `cpu_threads` 64, `io_threads` 8 |
| Coldness | smallest gap 6.14 GiB (6,597,701,632 bytes), above GAP_MIN of 6 GiB; `filler_bytes` 0 on every row; `disk`/`needed` ≥ 1.0013 on every timed row except the decode-only readers, whose byte read is untimed |
| Errors | 0 errors, 0 timeouts. One `settle_timeout` row: 2026-10-26 TS256k ticker1 `pa_coal` round 1 (wall 0.088 s); `pa_coal` enters no gate. `check_results.py hdd-4M-586c4fb` printed `FAIL 1 problems in 930 rows` for that row alone |
| Log end | the wrapper wrote the exit status to its own task output, not to the log, so the log has no `DONE rc=0` line; the log ends with the restore line `recordsize=1M primarycache=metadata`, and all 930 rows are present |

### Gate

| gate | 2026-10-26 first run | 2026-10-26 second run | limit | 2018-06-13 second run |
|---|---|---|---|---|
| G1 full | 0.956 | 0.835 PASS | 1.10 | 0.747 PASS |
| G2 cols3 | 0.688 | 0.982 PASS | 1.10 | 0.865 PASS |
| G3 tickers10 | 1.061 | 0.990 PASS | 1.00 | 0.912 PASS |
| G4 TS256k/T256k full | 1.065 | 1.004 PASS | 1.10 | 1.103 FAIL |
| G5 full | 0.051 | 0.024 PASS | 0.10 | 0.063 PASS |
| G5 cols3 | 0.086 | 0.044 PASS | 0.10 | 0.019 PASS |
| G5 ticker1 | 0.052 | 0.087 PASS | 0.10 | 0.036 PASS |
| G5 tickers10 | 0.053 | 0.113 **FAIL** | 0.10 | 0.048 PASS |

`gate.py` printed `GATE 2026-10-26 G1-G5 FAIL` and `GATE 2018-06-13 (reported, not gating) G1-G5
FAIL`. G6 and G7 (Tasks 3 and 4) were not re-run.

What moved, from `gate.py`'s D9 medians (2026-10-26, reader `pa`):

- G3: T256k tickers10 0.620 → 0.570 s (0.919×); Z256k, read by the unchanged stock wheel, 0.584
  → 0.576 s (0.986×). The fortify fix accounts for the change, as the warm runs predicted.
- G2: T256k cols3 1.738 → 2.389 s, with disk bytes 1673.5 → 2558.5 MB and CPU 4.225 → 3.137 s;
  Z256k cols3 2.526 → 2.433 s. More bytes read from disk for less CPU is ZFS prefetch and copy
  placement, not the build.

### G5 tickers10: is `tpq_query` slower than pyarrow?

On cold reads, by 3–14%; warm, no. The 2026-10-26 T256k tickers10 medians were pa 0.570 s and
cpp 0.643 s. The harness runs
`tpq_query` once per ticker (10 processes) and pyarrow once for all ten, and in each round the two
readers read different copies. The follow-up separated those:

| measurement (2026-10-26 T256k tickers10) | pa | cpp | source |
|---|---|---|---|
| warm, file cached, 64 threads | 0.389 s (one process) | 0.305 s (process per ticker) | `g5-warm.log` |
| cold, one copy, readbench children, 10 rounds | median 0.592 s | median 0.675 s | `g5cold.jsonl` |
| cold, one copy, remount + 6.4 GB filler + 3 s, 8 rounds | median 0.686 s | 0.707 s (64 threads), 0.713 s (8 threads) | `g5var.jsonl` |

- With the file cached, `tpq_query` is as fast as pyarrow or faster.
- The two cold tests on one copy put `tpq_query` 14% and 3% behind pyarrow, slower in 8 of 10
  paired rounds (`g5cold.jsonl`; the two it won were pyarrow outliers, 1.370 and 0.998 s) and 6
  of 8 (`g5var.jsonl`, 64 and 8 threads alike). The gap is real but small and varies; pyarrow
  itself moved from 0.592 s to 0.686 s between the tests. Its cause was not found.
- Cold, `tpq_query` uses more CPU: median 1.28 s against 0.97 s (`g5cold.jsonl`). Warm the two
  overlap (`g5cpu-warm.log`: cpp 1.24–1.34 s at 64 threads and 0.68 s at 8, pa 1.00–1.78 s).
  Each of the 10 processes starts its thread pools inside the timed region; 8 threads read as
  fast as 64.
- Pyarrow run as one process per ticker, as the harness runs `tpq_query`, took a median 1.097 s
  (`g5var.jsonl`): a fresh Python process pays about 40 ms on its first read. The per-process
  layout is cheaper for `tpq_query` than for pyarrow, not dearer.
- 5 of the 10 reads of each reader in `g5cold.jsonl` had `settle_timeout`; the reader order was
  shuffled each round, so both readers carry it equally.

### Cold reads by thread count (HDD)

`thr.sh`: one copy each of 2026-10-26 Z256k (stock pyarrow) and T256k (fork), written in that
order at recordsize 4M; per read a fresh process, `pa.set_cpu_count(n)` (`use_threads=False` at
n = 1), a 6.4 GB filler read, then a remount and 3 s quiet; 5 rounds of the 24 cells in shuffled
order; every read used mimalloc. Medians of `thr-2026-10-26.jsonl`:

| query | threads | Z256k wall | T256k wall | T/Z | CPU s Z / T |
|---|---|---|---|---|---|
| full | 1 | 8.456 | 8.470 | 1.002 | 8.70 / 8.66 |
| full | 4 | 3.169 | 2.511 | 0.792 | 9.87 / 9.41 |
| full | 8 | 2.052 | 1.424 | 0.694 | 10.74 / 9.95 |
| full | 64 | 2.021 | 1.277 | 0.632 | 34.63 / 35.04 |
| cols3 | 1 | 4.320 | 2.815 | 0.652 | 2.57 / 2.48 |
| cols3 | 4 | 4.218 | 2.135 | 0.506 | 2.77 / 2.75 |
| cols3 | 8 | 3.967 | 2.189 | 0.552 | 3.01 / 3.01 |
| cols3 | 64 | 4.086 | 2.166 | 0.530 | 3.24 / 3.05 |
| tickers10 | 1 | 0.888 | 0.853 | 0.960 | 0.55 / 0.54 |
| tickers10 | 4 | 0.689 | 0.634 | 0.921 | 0.61 / 0.60 |
| tickers10 | 8 | 0.653 | 0.628 | 0.961 | 0.63 / 0.64 |
| tickers10 | 64 | 0.661 | 0.631 | 0.954 | 0.92 / 0.97 |

- Decoding T256k costs the same CPU as Z256k at every thread count. At 1 thread the full read
  is bound by decode and the two take the same time.
- T256k is not slower in any cell beyond noise; the one cell above 1.000 is full at 1 thread
  (1.002). Its advantage grows where the disk, not decode, bounds the read.
- One copy per format means the T/Z gap includes where each copy lies on the platters; cols3,
  the most seek-bound, is most exposed (Z256k cols3 here 4.0–4.3 s against the gate's 2.4 s).
  The gate's six rotated copies give cols3 0.69–0.98×. The comparisons across thread counts
  within a format do not depend on placement.
- Thread counts past the best: tickers10 gains nothing past 4, cols3 nothing past 4 on T256k
  (2.815 s at 1, 2.135 s at 4), full little past 8 (T256k 1.424 s at 8, 1.277 s at 64).

### Sizes

T256k is 1,373,441,547 bytes against Z256k's 1,608,470,333 on 2026-10-26 (0.854×), and
359,758,628 against 479,083,503 on 2018-06-13 (0.751×) (`~/tmp/tparq-bench/gate/readset/`).

### Decision (2026-12-01)

The trade store uses tparquet's PCODEC compression (T256k). On HDD, with the fixed build, it reads
no slower than Z256k beyond noise at 1, 4, 8 and 64 threads (one copy per format, so the size of its
lead depends on placement), decodes at the same CPU cost, and is 15–25% smaller. This repo's part
ends with the choice of format; the data format itself is settled in the Massive ETL work.
