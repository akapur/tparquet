"""Stub of ETL's rilogging: the names the snapshot imports, as no-ops (D2 of
docs/plans/2026-11-22-P2-trade-store-gate.md). get_logger raises RuntimeError, as rilogging does when
logging is not configured, so trades/log.py's logger() returns None and nothing is logged."""

from enum import Enum


class BoundLogger:
    pass


def get_logger() -> BoundLogger:
    raise RuntimeError("logging is not configured in the ETL snapshot")


class Subject(Enum):
    DEPENDENCY = "dependency"


class Status(Enum):
    FAILURE = "failure"
