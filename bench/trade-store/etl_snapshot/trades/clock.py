import datetime
import zoneinfo

ET = zoneinfo.ZoneInfo("America/New_York")
_NS_PER_SECOND = 10**9


def et_ns(d: datetime.date, hour: int, minute: int) -> int:
    local = datetime.datetime(d.year, d.month, d.day, hour, minute, tzinfo=ET)
    return int(local.timestamp()) * _NS_PER_SECOND


def midnight_et_ns(d: datetime.date) -> int:
    return et_ns(d, 0, 0)
