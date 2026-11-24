# ETL transform snapshot

A copy of the Massive trades transform from ETL commit `1bed4bbf`
(`~/Development/ETL/packages/massiveetl/src/massiveetl/equities/us/`): `trade_conditions.py` and
`trades/{transform,checks,clock,conditions_columnar,enums,log}.py`, with the package `__init__.py`
files (empty in ETL too).

The only edits are the imports: `massiveetl.equities.us.` became `etl_snapshot.`, and ETL's
`rilogging` is replaced by `rilogging.py` here, a stub that defines the names the snapshot imports
as no-ops (its `get_logger` raises `RuntimeError`, so `trades/log.py`'s `logger()` returns `None`).
`diff` against `git -C ~/Development/ETL show 1bed4bbf:<path>` shows nothing else.

The snapshot exists to test the format: `bench/trade-store/harness/make_reference.py` uses it to
build, from the Massive CSVs (`docs/plans/2026-11-22-P2-trade-store-gate.md`, D3 and D3a):

- **R** (`<day>.R.arrow`): ETL's output as is, every column not null, `ticker` as `string`, the
  timestamps `timestamp[ns, tz=UTC]` (ETL's absent value is 0).
- **E** (`<day>.E.arrow`): `encode_offsets(R)` (`harness/common.py`), where
  `participant_timestamp` and `trf_timestamp` are `int64` `sip_timestamp − v`, with no special
  case for 0. It is lossless: `decode_offsets(E) == R`. The gate files are written from E.
 ETL's own tests remain the authority on the
transform; `harness/test_make_reference.py` checks that this copy matches ETL's output on a slice.
