import time
from datetime import UTC, datetime, timedelta

import pytest

from aemet_api.domain.models import Aggregation
from aemet_api.domain.timeutils import get_bucket_start, to_madrid_time

# TODO: monthly buckets, naive/ambiguous input in localize()

tzset = getattr(time, "tzset", None)  # not available on Windows


def bucket_labels(first: datetime, hours: int, aggregation: Aggregation) -> list[str]:
    instants = (first + timedelta(minutes=10 * i) for i in range(hours * 6))
    keys = dict.fromkeys(get_bucket_start(t, aggregation) for t in instants)
    return [to_madrid_time(k).isoformat() for k in keys]


def test_hourly_end_of_dst() -> None:
    assert bucket_labels(datetime(2026, 10, 24, 23, tzinfo=UTC), 4, Aggregation.HOURLY) == [
        "2026-10-25T01:00:00+02:00",
        "2026-10-25T02:00:00+02:00",
        "2026-10-25T02:00:00+01:00",
        "2026-10-25T03:00:00+01:00",
    ]


def test_hourly_start_of_dst() -> None:
    assert bucket_labels(datetime(2026, 3, 29, 0, tzinfo=UTC), 2, Aggregation.HOURLY) == [
        "2026-03-29T01:00:00+01:00",
        "2026-03-29T03:00:00+02:00",
    ]


@pytest.mark.parametrize(
    ("first", "hours", "label"),
    [
        (datetime(2026, 10, 24, 22, tzinfo=UTC), 25, "2026-10-25T00:00:00+02:00"),
        (datetime(2026, 3, 28, 23, tzinfo=UTC), 23, "2026-03-29T00:00:00+01:00"),
    ],
)
def test_daily_dst_day(first: datetime, hours: int, label: str) -> None:
    assert bucket_labels(first, hours, Aggregation.DAILY) == [label]


@pytest.mark.skipif(tzset is None, reason="needs time.tzset")
def test_server_timezone_does_not_matter(monkeypatch: pytest.MonkeyPatch) -> None:
    assert tzset is not None
    monkeypatch.setenv("TZ", "Asia/Tokyo")
    tzset()
    try:
        labels = bucket_labels(datetime(2026, 10, 24, 23, tzinfo=UTC), 4, Aggregation.HOURLY)
        assert labels[2] == "2026-10-25T02:00:00+01:00"
    finally:
        monkeypatch.undo()
        tzset()
