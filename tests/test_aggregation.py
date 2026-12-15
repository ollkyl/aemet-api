from datetime import UTC, datetime

import pytest

from aemet_api.domain.aggregation import aggregate
from aemet_api.domain.models import Aggregation, Measurement

# TODO: daily/monthly means, several buckets in one call


def test_missing_values_are_ignored() -> None:
    data = [
        Measurement("89064", "JCI", datetime(2026, 7, 1, 10, 0, tzinfo=UTC), 1.0, None, None),
        Measurement("89064", "JCI", datetime(2026, 7, 1, 10, 10, tzinfo=UTC), None, None, None),
        Measurement("89064", "JCI", datetime(2026, 7, 1, 10, 20, tzinfo=UTC), 3.0, None, None),
    ]

    [point] = aggregate(data, Aggregation.HOURLY)

    assert point.temperature == pytest.approx(2.0)
    assert point.pressure is None
