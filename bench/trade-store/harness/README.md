# The trade-store bench harness

Copied on 2026-11-22 from `~/Development/ETL/tmp/fmtbench/`: its top-level files only (every
top-level `*.py`, `*.sh`, `*.json` and `requirements.txt`; no results, logs or summaries). The
`smoke/` subdirectory was left out on purpose: its three scripts were one-off checks of the
harness's own `make_formats.py` and `writes.jsonl` (two import `make_formats` or `common`), and
nothing in the copy references them. This copy is now the maintained harness for the format's
trade-store benchmarks; the ETL directory is no longer the source of truth. The first commit
that added it is the verbatim copy, so `git log -p` shows every change since.

## Paths

Every path is an environment variable with a default:

| variable | default | what |
|---|---|---|
| `B` | the script's own directory | the harness |
| `DATA` | `~/tmp/tparq-bench/gate` | generated files: the reference table `<day>.R.arrow` and the encoded table `<day>.E.arrow` (below), `readset/`, `results.jsonl`, `writes.jsonl`, `logs/`, `summary.md`; never committed |
| `PY_STOCK` | `target/bench/venv-stock-cp314/bin/python` | stock pyarrow 26.0.1 (`make -C bench/trade-store venv-stock`) |
| `PY_FORK` | `target/cpp/venv-fork-cp314/bin/python` | the forked pyarrow (`make -C cpp pyarrow-venv`) |
| `TPQ_QUERY` | `target/cpp/build-tpq-query/tpq_query` | the C++ query tool (`make -C cpp tpq-query`) |
| `MASSIVE` | `~/Development/ETL/tmp/massive/trades_v1` | the Massive trade CSVs `<day>.csv.gz`, read by `make_reference.py` and `test_make_reference.py` |
| `ETL_PY` | `~/Development/ETL/.venv/bin/python` | ETL's own venv, run read-only by `test_make_reference.py` to check the snapshot against ETL's output |

`PY_FORK` and `TPQ_QUERY` are used by the gate's readers
(`docs/plans/2026-11-22-P2-trade-store-gate.md`, Task 5).

## The reference table R and the encoded table E

`make_reference.py DAY` (stock venv) runs the ETL snapshot (`../etl_snapshot/`, ETL commit
`1bed4bbf`) on the Massive CSV `MASSIVE/<DAY>.csv.gz` and writes two uncompressed Arrow IPC files
to `DATA`:

- `<day>.R.arrow`, **R**: ETL's output as is. Every column is not null, `ticker` is `string`,
  `sip_timestamp`, `participant_timestamp` and `trf_timestamp` are `timestamp[ns, tz=UTC]`, and
  ETL writes an absent timestamp as 0.
- `<day>.E.arrow`, **E** = `encode_offsets(R)` (`common.py`): `participant_timestamp` and
  `trf_timestamp` become `int64` `sip_timestamp − v`, with no special case for 0 (an absent value
  becomes `sip_timestamp`). `decode_offsets(E) == R` exactly. `load_source(day)` returns E, and
  the gate files are written from E. Its sizes are not comparable with the 2026-11-16/18 runs,
  whose old encoding mapped 0 to 0.

## Tests

`make -C bench/trade-store harness-test` runs each `test_*.py` as a script with `PY_STOCK`.
