import datetime
import gzip
from typing import TYPE_CHECKING

import polars as pl

from etl_snapshot.trades.checks import DayCheckFailure, fail_if
from etl_snapshot.trades.clock import et_ns, midnight_et_ns
from etl_snapshot.trades.conditions_columnar import (
    DECODED_SCHEMA,
    decode_conditions,
)
from etl_snapshot.trades.enums import (
    Correction,
    Exchange,
    HoursOrSoldCondition,
    Tape,
    TradeDetailCondition,
    TteReasonCondition,
)

if TYPE_CHECKING:
    from pathlib import Path

STRING_COLUMNS = ("ticker", "conditions", "id", "price", "size")
INT_COLUMNS = (
    "correction",
    "exchange",
    "participant_timestamp",
    "sequence_number",
    "sip_timestamp",
    "tape",
    "trf_id",
    "trf_timestamp",
)
SOURCE_SCHEMA = dict.fromkeys(STRING_COLUMNS, pl.String) | dict.fromkeys(
    INT_COLUMNS, pl.Int64
)

_UTC_NS = pl.Datetime("ns", "UTC")
TIMESTAMP_COLUMNS = ("sip_timestamp", "participant_timestamp", "trf_timestamp")
STORED_SCHEMA: dict[str, pl.DataType] = {
    "ticker": pl.String(),
    "sip_timestamp": _UTC_NS,
    "sequence_number": pl.Int64(),
    "participant_timestamp": _UTC_NS,
    "trf_timestamp": _UTC_NS,
    "price_e6": pl.Int64(),
    "size_e6": pl.Int64(),
    "exchange": pl.UInt8(),
    "trf": pl.UInt8(),
    "tape": pl.UInt8(),
    "correction": pl.UInt8(),
} | DECODED_SCHEMA
SORT_KEY = ("ticker", "sip_timestamp", "sequence_number")

FIRST_23X5_DATE = datetime.date(2026, 12, 7)
TAPE_PASSTHROUGH_FROM = datetime.date(2026, 9, 22)
DUPLICATE_ID_FROM = datetime.date(2016, 10, 24)
TRF_TIMESTAMP_FILLER_ERA = (datetime.date(2015, 7, 27), datetime.date(2016, 10, 21))
CTA_PARTICIPANT_FILLER_ERA = (datetime.date(2015, 7, 27), datetime.date(2015, 7, 31))

_DECIMAL = r"^([0-9]+)(?:\.([0-9]{1,6}))?$"
_MAX_SIGNIFICANT_DIGITS = 16
_TICKER_SYNTAX = r"^[A-Z]+(?:p[A-Z]?)?[rw]?(?:\.[A-Z]+){0,2}$"
_MAX_TICKER_LENGTH = 9
_VALID_EXCHANGES = [
    e.value
    for e in Exchange
    if 1 <= e <= Exchange.F and e not in {Exchange.E, Exchange.S}
]

_CORRECTION_PAIRS = (
    (Correction.LATER_CORRECTED, Correction.CORRECTION_RECORD),
    (Correction.LATER_ERRONEOUS, Correction.ERROR_RECORD),
    (Correction.LATER_CANCELLED, Correction.CANCEL_RECORD),
)
_CORRECTION_RECORDS = [
    Correction.CANCEL_RECORD,
    Correction.ERROR_RECORD,
    Correction.CORRECTION_RECORD,
]
_LATE_REPORT_CONDITIONS = (
    HoursOrSoldCondition.FORM_T,
    HoursOrSoldCondition.EXTENDED_HOURS_SOLD_OUT_OF_SEQUENCE,
    TradeDetailCondition.PRIOR_REFERENCE_PRICE,
    HoursOrSoldCondition.SOLD_LAST,
    HoursOrSoldCondition.SOLD_OUT_OF_SEQUENCE,
    TradeDetailCondition.SOLD_OUT_OF_SEQUENCE_STOPPED_STOCK,
)
_NS_PER_SECOND = 10**9
_EXCHANGE_LATENCY_NS = (-10 * _NS_PER_SECOND, 60 * _NS_PER_SECOND)
_MIN_TRF_LATENCY_NS = -10 * _NS_PER_SECOND
_LATE_REPORT_LATENCY_NS = 4 * 3600 * _NS_PER_SECOND

_FINRA_UNSPLIT_DATES = (datetime.date(2006, 8, 1), datetime.date(2006, 9, 29))
_TRF_RULES: tuple[tuple[int, datetime.date, datetime.date, Exchange], ...] = (
    (201, datetime.date(2020, 1, 2), datetime.date.max, Exchange.FINRA_NYSE_TRF),
    (
        202,
        datetime.date(2020, 1, 2),
        datetime.date.max,
        Exchange.FINRA_NASDAQ_TRF_CARTERET,
    ),
    (
        203,
        datetime.date(2020, 1, 2),
        datetime.date.max,
        Exchange.FINRA_NASDAQ_TRF_CHICAGO,
    ),
    (
        10,
        datetime.date(2007, 7, 9),
        datetime.date(2019, 12, 31),
        Exchange.FINRA_NYSE_TRF,
    ),
    (
        11,
        datetime.date(2007, 1, 1),
        datetime.date(2007, 12, 31),
        Exchange.FINRA_NYSE_TRF,
    ),
    (
        12,
        datetime.date(2006, 10, 2),
        datetime.date(2019, 12, 31),
        Exchange.FINRA_NASDAQ_TRF_CARTERET,
    ),
    (2, datetime.date.min, datetime.date(2007, 9, 21), Exchange.BSE_TRF),
    (
        2,
        datetime.date(2018, 9, 10),
        datetime.date(2019, 12, 31),
        Exchange.FINRA_NASDAQ_TRF_CHICAGO,
    ),
    (3, datetime.date.min, datetime.date(2008, 12, 31), Exchange.NSX_TRF),
)


def read_source_csv(path: Path) -> pl.DataFrame:
    with gzip.open(path, "rt", newline="") as f:
        header = f.readline().rstrip("\r\n").split(",")
    if len(header) != len(SOURCE_SCHEMA) or set(header) != SOURCE_SCHEMA.keys():
        raise DayCheckFailure(
            check="source-columns",
            decision=None,
            row_count=1,
            sample=[{"header": ",".join(header)}],
        )
    return pl.read_csv(path, schema_overrides=SOURCE_SCHEMA).select(
        SOURCE_SCHEMA.keys()
    )


def check_trade_date_open(trade_date: datetime.date) -> None:
    if trade_date >= FIRST_23X5_DATE:
        raise DayCheckFailure(
            check="23x5-gate",
            decision=31,
            row_count=1,
            sample=[{"trade_date": trade_date.isoformat()}],
        )


def convert_columns(raw: pl.DataFrame, trade_date: datetime.date) -> pl.DataFrame:
    check_trade_date_open(trade_date)
    price_e6, price_bad = _decimal_e6("price")
    size_e6, size_bad = _decimal_e6("size")
    fail_if(raw, price_bad, "price-format", 17)
    fail_if(raw, size_bad, "size-format", 17)

    sip_timestamp = pl.col("sip_timestamp")
    fail_if(
        raw, sip_timestamp.is_null() | (sip_timestamp == 0), "sip-timestamp-zero", 30
    )
    window = (et_ns(trade_date, 3, 58), et_ns(trade_date, 20, 2))
    fail_if(raw, ~sip_timestamp.is_between(*window), "sip-timestamp-window", 31)

    tape_codes = _stored_tape_codes(trade_date)
    fail_if(raw, ~pl.col("tape").is_in(list(tape_codes)), "tape", 23)
    stored_tape = pl.col("tape").replace_strict(tape_codes, return_dtype=pl.UInt8)
    fail_if(raw, _off_majority_tape(raw, stored_tape), "tape-per-ticker", 23)

    fail_if(raw, ~pl.col("exchange").is_in(_VALID_EXCHANGES), "exchange", 24)

    stored_trf, trf_bad = _stored_trf(trade_date)
    fail_if(raw, trf_bad, "trf", 25)

    ticker = pl.col("ticker")
    ticker_bad = (ticker.str.len_chars() > _MAX_TICKER_LENGTH) | ~ticker.str.contains(
        _TICKER_SYNTAX
    )
    fail_if(raw, ticker_bad, "ticker-syntax", 27)

    sequence_number = pl.col("sequence_number")
    fail_if(
        raw, sequence_number.is_null() | (sequence_number <= 0), "sequence-number", 20
    )

    return raw.with_columns(
        price_e6=price_e6,
        size_e6=size_e6,
        tape=stored_tape,
        trf=stored_trf,
        exchange=pl.col("exchange").cast(pl.UInt8),
        # An out-of-range correction becomes null, which correction-groups rejects.
        correction=pl.col("correction").cast(pl.UInt8, strict=False),
    )


def _decimal_e6(column: str) -> tuple[pl.Expr, pl.Expr]:
    whole = pl.col(column).str.extract(_DECIMAL, 1)
    fraction = pl.col(column).str.extract(_DECIMAL, 2).fill_null("").str.pad_end(6, "0")
    digits = pl.concat_str(whole, fraction)
    value = digits.cast(pl.Int64, strict=False)
    significant = (
        digits.str.strip_chars_start("0").str.strip_chars_end("0").str.len_chars()
    )
    return value, value.is_null() | (significant > _MAX_SIGNIFICANT_DIGITS)


def _stored_tape_codes(trade_date: datetime.date) -> dict[int, int]:
    if trade_date < TAPE_PASSTHROUGH_FROM:
        return {Tape.A: Tape.CTA_UNSPLIT, Tape.C: Tape.C}
    return {t: t for t in (Tape.A, Tape.B, Tape.C)}


def _off_majority_tape(raw: pl.DataFrame, stored_tape: pl.Expr) -> pl.Series:
    # Counting rows off the ticker's majority tape names the stray prints only.
    majority_tape = (
        pl.col("tape")
        .sort_by(["tape_rows", "tape"], descending=[True, False])
        .first()
        .over("ticker")
    )
    return (
        raw.select("ticker", stored_tape.alias("tape"))
        .with_columns(tape_rows=pl.len().over("ticker", "tape"))
        .select(pl.col("tape") != majority_tape)
        .to_series()
    )


def _stored_trf(trade_date: datetime.date) -> tuple[pl.Expr, pl.Expr]:
    codes = {
        raw: stored
        for raw, first, last, stored in _TRF_RULES
        if first <= trade_date <= last
    }
    trf_id = pl.col("trf_id")
    no_trf = trf_id.fill_null(0) == 0
    on_adf = pl.col("exchange") == Exchange.D
    mapped = trf_id.replace_strict(codes, default=None, return_dtype=pl.UInt8)
    bad = ~no_trf & (~on_adf | mapped.is_null())
    unsplit = _FINRA_UNSPLIT_DATES[0] <= trade_date <= _FINRA_UNSPLIT_DATES[1]
    stored = (
        pl.when(no_trf & on_adf & unsplit)
        .then(pl.lit(Exchange.FINRA_UNSPLIT, pl.UInt8))
        .when(no_trf)
        .then(pl.lit(Exchange.NONE, pl.UInt8))
        .otherwise(mapped)
    )
    return stored, bad


def transform_day(raw: pl.DataFrame, trade_date: datetime.date) -> pl.DataFrame:
    frame = convert_columns(raw, trade_date)
    _check_correction_groups(frame)
    _check_duplicate_ids(frame, trade_date)
    frame = _check_trf_timestamps(frame, trade_date)
    frame = _check_participant_timestamps(frame, trade_date)
    frame = decode_conditions(
        frame.with_columns(pl.col(TIMESTAMP_COLUMNS).fill_null(0)), trade_date
    )
    return frame.sort(SORT_KEY).select(
        pl.col(name).cast(dtype) for name, dtype in STORED_SCHEMA.items()
    )


def _check_correction_groups(frame: pl.DataFrame) -> None:
    group = ("ticker", "sequence_number")
    correction = pl.col("correction")
    rows = pl.len().over(group)
    low, high = correction.min().over(group), correction.max().over(group)
    shared = [
        pl.col(c).n_unique().over(group) == 1 for c in ("exchange", "tape", "trf")
    ]
    regular = (rows == 1) & (correction == Correction.REGULAR)
    pair = (
        (rows == 2)  # noqa: PLR2004
        & (correction.null_count().over(group) == 0)
        & pl.any_horizontal((low == a) & (high == b) for a, b in _CORRECTION_PAIRS)
        & pl.all_horizontal(shared)
    )
    fail_if(frame, ~(regular | pair), "correction-groups", 20)


def _check_duplicate_ids(frame: pl.DataFrame, trade_date: datetime.date) -> None:
    if trade_date < DUPLICATE_ID_FROM:
        return
    candidate = (pl.col("id").fill_null("") != "") & ~pl.col("correction").is_in(
        _CORRECTION_RECORDS
    )
    repeated = candidate.sum().over("ticker", "exchange", "trf", "id") > 1
    fail_if(frame, candidate & repeated, "duplicate-id", 21)


def _check_trf_timestamps(
    frame: pl.DataFrame, trade_date: datetime.date
) -> pl.DataFrame:
    midnight = midnight_et_ns(trade_date)
    trf_timestamp = pl.col("trf_timestamp")
    at_midnight = trf_timestamp.eq_missing(midnight)
    trf_id = pl.col("trf_id").fill_null(0)
    first, last = TRF_TIMESTAMP_FILLER_ERA
    if first <= trade_date <= last:
        filler = trf_id.is_in([0, 10])
        bad = (filler & ~at_midnight) | ((trf_id == 12) & at_midnight)  # noqa: PLR2004
        fail_if(frame, bad, "trf-timestamp", 29)
        return frame.with_columns(
            trf_timestamp=pl.when(filler).then(0).otherwise(trf_timestamp)
        )
    bad = at_midnight | ((trf_id == 0) & (trf_timestamp.fill_null(0) != 0))
    fail_if(frame, bad, "trf-timestamp", 29)
    return frame


def _check_participant_timestamps(
    frame: pl.DataFrame, trade_date: datetime.date
) -> pl.DataFrame:
    midnight = midnight_et_ns(trade_date)
    participant = pl.col("participant_timestamp")
    at_midnight = participant.eq_missing(midnight)

    first, last = CTA_PARTICIPANT_FILLER_ERA
    cta_filler = pl.lit(first <= trade_date <= last) & (
        pl.col("tape") == Tape.CTA_UNSPLIT
    )
    fail_if(frame, cta_filler & ~at_midnight, "participant-timestamp", 32)
    bzx_close_filler = (
        (pl.col("exchange") == Exchange.Z)
        & _has_condition(TteReasonCondition.CORRECTED_CONSOLIDATED_CLOSE)
        & at_midnight
    )
    frame = frame.with_columns(
        participant_timestamp=pl.when(cta_filler | bzx_close_filler)
        .then(0)
        .otherwise(participant)
    )

    latency = pl.col("sip_timestamp") - participant
    checked = (participant.fill_null(0) != 0) & ~pl.col("correction").is_in(
        _CORRECTION_RECORDS
    )
    late_report_ok = _has_condition(*_LATE_REPORT_CONDITIONS) & (
        participant >= midnight
    )
    trf_bad = (latency < _MIN_TRF_LATENCY_NS) | (
        (latency > _LATE_REPORT_LATENCY_NS) & ~late_report_ok
    )
    bad = checked & (
        pl.when(pl.col("trf") == Exchange.NONE)
        .then(~latency.is_between(*_EXCHANGE_LATENCY_NS))
        .otherwise(trf_bad)
    )
    fail_if(frame, bad, "participant-timestamp", 32)
    return frame


def _has_condition(*condition_ids: int) -> pl.Expr:
    return (
        pl.col("conditions")
        .fill_null("")
        .str.split(",")
        .list.eval(pl.element().str.to_integer(strict=False).is_in(condition_ids))
        .list.any()
    )
