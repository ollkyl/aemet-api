from datetime import UTC, datetime
from typing import assert_never
from zoneinfo import ZoneInfo

from aemet_api.domain.models import Aggregation

MADRID_TZ = ZoneInfo("Europe/Madrid")


def localize(value: datetime) -> datetime:
    # naive input is Madrid time; times repeated or skipped by DST get fold=0,
    # i.e. the offset before the switch
    if value.tzinfo is None:
        return value.replace(tzinfo=MADRID_TZ)
    return value


def to_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        raise ValueError("Datetime must be timezone-aware")
    return value.astimezone(UTC)


def to_madrid_time(value: datetime) -> datetime:
    return value.astimezone(MADRID_TZ)


def get_bucket_start(instant: datetime, aggregation: Aggregation) -> datetime:
    # bucket start in UTC, not Madrid time: same-tzinfo datetimes compare by wall clock
    # and ignore `fold`, which would merge the two 02:00 hours in October
    local = to_utc(instant).astimezone(MADRID_TZ)
    match aggregation:
        case Aggregation.NONE:
            start = local
        case Aggregation.HOURLY:
            start = local.replace(minute=0, second=0, microsecond=0)
        case Aggregation.DAILY:
            start = datetime(local.year, local.month, local.day, tzinfo=MADRID_TZ)
        case Aggregation.MONTHLY:
            start = datetime(local.year, local.month, 1, tzinfo=MADRID_TZ)
        case _:
            assert_never(aggregation)
    return start.astimezone(UTC)
