import datetime
from dataclasses import dataclass
from typing import TYPE_CHECKING

from etl_snapshot.trades.enums import (
    CONDITION_ENUMS,
    ENUM_OF_ID,
    SLOT_OF,
    TRADE_THROUGH_EXEMPT_ID,
    VALID_CODES,
    Sip,
    TradeDetailCondition,
)

if TYPE_CHECKING:
    from collections.abc import Sequence
    from enum import IntEnum

CONTINGENT_UTP_START = datetime.date(2015, 8, 3)
MAX_UNPARSED = 4


@dataclass(frozen=True)
class ParsedConditions:
    settlement: int
    tte_reason: int
    hours_or_sold: int
    trade_detail: int
    trade_through_exempt_flag: bool
    unparsed: tuple[int, ...]
    problems: frozenset[str]


@dataclass(frozen=True)
class _Candidate:
    position: int
    condition_id: int
    code: int


def _slot_and_code(
    condition_id: int, sip: Sip, trade_date: datetime.date
) -> tuple[int, int] | str:
    """The (slot, stored code) for an ID, or the problem that keeps it unparsed."""
    if (
        condition_id == TradeDetailCondition.CONTINGENT_UTP
        and trade_date < CONTINGENT_UTP_START
    ):
        return SLOT_OF[TradeDetailCondition], TradeDetailCondition.STOCK_OPTION.value
    enum = ENUM_OF_ID.get(condition_id)
    if enum is None:
        return "unknown-id"
    if condition_id not in VALID_CODES[sip][enum]:
        return "invalid-for-sip"
    return SLOT_OF[enum], condition_id


def parse_conditions(
    ids: Sequence[int], sip: Sip, trade_date: datetime.date
) -> ParsedConditions:
    problems: set[str] = set()
    flag = False
    candidates: dict[int, list[_Candidate]] = {slot: [] for slot in SLOT_OF.values()}
    placed_slots: list[int] = []
    unparsed: list[tuple[int, int]] = []

    for position, condition_id in enumerate(ids):
        if condition_id == TRADE_THROUGH_EXEMPT_ID:
            flag = True
            if position != len(ids) - 1:
                problems.add("out-of-order")
            continue
        placement = _slot_and_code(condition_id, sip, trade_date)
        if isinstance(placement, str):
            problems.add(placement)
            unparsed.append((position, condition_id))
            continue
        slot, code = placement
        candidates[slot].append(_Candidate(position, condition_id, code))
        placed_slots.append(slot)

    if placed_slots != sorted(placed_slots):
        problems.add("out-of-order")

    values: dict[type[IntEnum], int] = {}
    for enum in CONDITION_ENUMS:
        slot_candidates = candidates[SLOT_OF[enum]]
        if not slot_candidates:
            values[enum] = enum["ABSENT"].value
        elif len(slot_candidates) == 1:
            values[enum] = slot_candidates[0].code
        else:
            values[enum] = enum["UNRESOLVED"].value
            problems.add("collision")
            unparsed.extend((c.position, c.condition_id) for c in slot_candidates)

    unparsed_ids = [condition_id for _, condition_id in sorted(unparsed)]
    if len(unparsed_ids) > MAX_UNPARSED:
        problems.add("too-many-unparsed")

    settlement, tte_reason, hours_or_sold, trade_detail = (
        values[enum] for enum in CONDITION_ENUMS
    )
    return ParsedConditions(
        settlement=settlement,
        tte_reason=tte_reason,
        hours_or_sold=hours_or_sold,
        trade_detail=trade_detail,
        trade_through_exempt_flag=flag,
        unparsed=tuple(unparsed_ids[:MAX_UNPARSED]),
        problems=frozenset(problems),
    )


def condition_ids(parsed: ParsedConditions, trade_date: datetime.date) -> list[int]:
    slot_values = (
        parsed.settlement,
        parsed.tte_reason,
        parsed.hours_or_sold,
        parsed.trade_detail,
    )
    ids = [
        TradeDetailCondition.CONTINGENT_UTP.value
        if code == TradeDetailCondition.STOCK_OPTION
        and trade_date < CONTINGENT_UTP_START
        else code
        for enum, code in zip(CONDITION_ENUMS, slot_values, strict=True)
        if code != enum["ABSENT"].value
    ]
    if parsed.trade_through_exempt_flag:
        ids.append(TRADE_THROUGH_EXEMPT_ID)
    return ids
