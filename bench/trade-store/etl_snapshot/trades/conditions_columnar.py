from typing import TYPE_CHECKING

import polars as pl

from etl_snapshot.trade_conditions import MAX_UNPARSED, parse_conditions
from etl_snapshot.trades.checks import fail_if
from etl_snapshot.trades.enums import Sip, Tape, sip_for_tape
from etl_snapshot.trades.log import logger
from etl_snapshot.rilogging import Status, Subject

if TYPE_CHECKING:
    import datetime

SLOT_COLUMNS = (
    "condition_settlement",
    "condition_tte_reason",
    "condition_hours_or_sold",
    "condition_trade_detail",
)
UNPARSED_COLUMNS = tuple(f"unparsed_{n}" for n in range(1, MAX_UNPARSED + 1))
DECODED_SCHEMA: dict[str, pl.DataType] = {
    **dict.fromkeys(SLOT_COLUMNS, pl.UInt8()),
    "trade_through_exempt_flag": pl.Boolean(),
    **dict.fromkeys(UNPARSED_COLUMNS, pl.UInt8()),
}

_CONDITIONS_FORMAT = r"^(?:[0-9]+(?:,[0-9]+)*)?$"
_SIP_OF_TAPE = {tape.value: sip_for_tape(tape).value for tape in Tape}
_KEY = ("_sip", "_conditions")


def decode_conditions(frame: pl.DataFrame, trade_date: datetime.date) -> pl.DataFrame:
    conditions = pl.col("conditions").fill_null("")
    fail_if(frame, ~conditions.str.contains(_CONDITIONS_FORMAT), "conditions-format", 2)
    keyed = frame.with_columns(
        _sip=pl.col("tape").replace_strict(_SIP_OF_TAPE, return_dtype=pl.UInt8),
        _conditions=conditions,
    )
    patterns = keyed.group_by(_KEY).len()
    decoded = pl.DataFrame(
        [
            _decode_pattern(Sip(sip), pattern, rows, trade_date)
            for sip, pattern, rows in patterns.iter_rows()
        ],
        schema={"_sip": pl.UInt8(), "_conditions": pl.String()} | DECODED_SCHEMA,
        orient="row",
    )
    return keyed.join(decoded, on=_KEY, how="left", maintain_order="left").drop(_KEY)


def _decode_pattern(
    sip: Sip, pattern: str, rows: int, trade_date: datetime.date
) -> tuple[int | str | bool, ...]:
    ids = [int(token) for token in pattern.split(",")] if pattern else []
    parsed = parse_conditions(ids, sip, trade_date)
    if parsed.problems and (log := logger()) is not None:
        log.error(
            "Trade condition pattern has parse problems; rows kept",
            trade_date=trade_date.isoformat(),
            sip=sip.name,
            conditions=pattern,
            problems=sorted(parsed.problems),
            row_count=rows,
            subject=Subject.DEPENDENCY,
            status=Status.FAILURE,
        )
    unparsed = parsed.unparsed + (0,) * (MAX_UNPARSED - len(parsed.unparsed))
    return (
        sip.value,
        pattern,
        parsed.settlement,
        parsed.tte_reason,
        parsed.hours_or_sold,
        parsed.trade_detail,
        parsed.trade_through_exempt_flag,
        *unparsed,
    )
