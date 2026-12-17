from datetime import UTC, datetime

import pytest

from aemet_api.domain.aggregation import aggregate
from aemet_api.domain.models import Aggregation, Measurement
from tests.fakes import make_series


def test_missing_values_are_ignored() -> None:
    data = [
        Measurement("89064", "JCI", datetime(2026, 7, 1, 10, 0, tzinfo=UTC), 1.0, None, None),
        Measurement("89064", "JCI", datetime(2026, 7, 1, 10, 10, tzinfo=UTC), None, None, None),
        Measurement("89064", "JCI", datetime(2026, 7, 1, 10, 20, tzinfo=UTC), 3.0, None, None),
    ]

    [point] = aggregate(data, Aggregation.HOURLY)

    assert point.temperature == pytest.approx(2.0)
    assert point.pressure is None


def test_hourly_means_per_bucket() -> None:
    # two hours, temperatures 0..5 and 6..11
    points = aggregate(make_series(datetime(2026, 7, 1, 10, tzinfo=UTC), 12), Aggregation.HOURLY)

    assert [p.timestamp.hour for p in points] == [10, 11]
    assert [p.temperature for p in points] == [pytest.approx(2.5), pytest.approx(8.5)]


def test_daily_mean_over_25_hour_day() -> None:
    # 25 hours from Madrid midnight on the day summer time ends, temperatures 0..149
    data = make_series(datetime(2026, 10, 24, 22, tzinfo=UTC), 25 * 6)

    [point] = aggregate(data, Aggregation.DAILY)

    assert point.timestamp == datetime(2026, 10, 24, 22, tzinfo=UTC)
    assert point.temperature == pytest.approx(74.5)
