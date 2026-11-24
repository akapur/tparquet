from enum import IntEnum

TRADE_THROUGH_EXEMPT_ID = 41
_HIGHEST_SIP_CONDITION_ID = 55


class Sip(IntEnum):
    CTA = 1
    UTP = 2


class Tape(IntEnum):
    A = 1
    B = 2
    C = 3
    CTA_UNSPLIT = 240


def sip_for_tape(tape: Tape) -> Sip:
    return Sip.UTP if tape is Tape.C else Sip.CTA


class Correction(IntEnum):
    REGULAR = 0
    LATER_CORRECTED = 1
    LATER_ERRONEOUS = 7
    LATER_CANCELLED = 8
    CANCEL_RECORD = 10
    ERROR_RECORD = 11
    CORRECTION_RECORD = 12


class Exchange(IntEnum):
    NONE = 0
    A = 1
    B = 2
    C = 3
    D = 4
    E = 5
    I = 6  # noqa: E741
    J = 7
    K = 8
    M = 9
    N = 10
    P = 11
    T = 12
    S = 13
    L = 14
    V = 15
    W = 16
    X = 17
    Y = 18
    Z = 19
    H = 20
    U = 21
    G = 22
    F = 23
    OTC = 62
    FINRA_NYSE_TRF = 201
    FINRA_NASDAQ_TRF_CARTERET = 202
    FINRA_NASDAQ_TRF_CHICAGO = 203
    BSE_TRF = 240
    NSX_TRF = 241
    FINRA_UNSPLIT = 242


class SettlementCondition(IntEnum):
    ABSENT = 0
    CASH_SALE = 7
    NEXT_DAY = 20
    SELLER = 29
    YELLOW_FLAG = 36
    UNRESOLVED = 255


class TteReasonCondition(IntEnum):
    ABSENT = 0
    CLOSING_PRINTS = 8
    DERIVATIVELY_PRICED = 10
    INTERMARKET_SWEEP = 14
    MARKET_CENTER_OPENING_TRADE = 17
    MARKET_CENTER_REOPENING_TRADE = 18
    MARKET_CENTER_CLOSING_TRADE = 19
    OPENING_PRINTS = 25
    REOPENING_PRINTS = 28
    CORRECTED_CONSOLIDATED_CLOSE = 38
    QUALIFIED_CONTINGENT_TRADE = 53
    UNRESOLVED = 255


class HoursOrSoldCondition(IntEnum):
    ABSENT = 0
    FORM_T = 12
    EXTENDED_HOURS_SOLD_OUT_OF_SEQUENCE = 13
    SOLD_LAST = 30
    SOLD_OUT_OF_SEQUENCE = 32
    UNRESOLVED = 255


class TradeDetailCondition(IntEnum):
    ABSENT = 0
    ACQUISITION = 1
    AVERAGE_PRICE = 2
    AUTOMATIC_EXECUTION = 3
    BUNCHED = 4
    BUNCHED_SOLD = 5
    CAP_ELECTION = 6
    CROSS = 9
    DISTRIBUTION = 11
    MARKET_CENTER_OFFICIAL_CLOSE = 15
    MARKET_CENTER_OFFICIAL_OPEN = 16
    PRICE_VARIATION = 21
    PRIOR_REFERENCE_PRICE = 22
    RULE_155 = 23
    RULE_127 = 24
    STOPPED_STOCK = 27
    SOLD_LAST_STOPPED_STOCK = 31
    SOLD_OUT_OF_SEQUENCE_STOPPED_STOCK = 33
    SPLIT = 34
    CONTINGENT_UTP = 35
    ODD_LOT = 37
    CONTINGENT_CTA = 52
    OPENING_REOPENING_TRADE_DETAIL = 55
    STOCK_OPTION = 240
    UNRESOLVED = 255


CONDITION_ENUMS: tuple[type[IntEnum], ...] = (
    SettlementCondition,
    TteReasonCondition,
    HoursOrSoldCondition,
    TradeDetailCondition,
)

SLOT_OF: dict[type[IntEnum], int] = {
    enum: slot for slot, enum in enumerate(CONDITION_ENUMS, start=1)
}

ENUM_OF_ID: dict[int, type[IntEnum]] = {
    member.value: enum
    for enum in CONDITION_ENUMS
    for member in enum
    if 1 <= member.value <= _HIGHEST_SIP_CONDITION_ID
}

VALID_CODES: dict[Sip, dict[type[IntEnum], frozenset[int]]] = {
    Sip.CTA: {
        SettlementCondition: frozenset({7, 20, 29}),
        TteReasonCondition: frozenset({8, 10, 14, 17, 18, 19, 38, 53}),
        HoursOrSoldCondition: frozenset({12, 13, 30, 32}),
        TradeDetailCondition: frozenset(
            {2, 3, 6, 9, 15, 16, 21, 22, 23, 24, 37, 52, 55, 240}
        ),
    },
    Sip.UTP: {
        SettlementCondition: frozenset({7, 20, 29, 36}),
        TteReasonCondition: frozenset({8, 10, 14, 17, 18, 25, 28, 38, 53}),
        HoursOrSoldCondition: frozenset({12, 13, 30, 32}),
        TradeDetailCondition: frozenset(
            {1, 2, 4, 5, 9, 11, 15, 16, 21, 22, 23, 27, 31, 33, 34, 35, 37, 240}
        ),
    },
}
