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
| `DATA` | `~/tmp/tparq-bench/gate` | generated files: the reference table `<day>.R.arrow`, `readset/`, `results.jsonl`, `writes.jsonl`, `logs/`, `summary.md`; never committed |
| `PY_STOCK` | `target/bench/venv-stock-cp314/bin/python` | stock pyarrow 26.0.1 (`make -C bench/trade-store venv-stock`) |
| `PY_FORK` | `target/cpp/venv-fork-cp314/bin/python` | the forked pyarrow (`make -C cpp pyarrow-venv`) |
| `TPQ_QUERY` | `target/cpp/build-tpq-query/tpq_query` | the C++ query tool (`make -C cpp tpq-query`) |

`PY_FORK` and `TPQ_QUERY` are used by the gate's readers
(`docs/plans/2026-11-22-P2-trade-store-gate.md`, Task 5).

## Tests

`make -C bench/trade-store harness-test` runs each `test_*.py` as a script with `PY_STOCK`.
