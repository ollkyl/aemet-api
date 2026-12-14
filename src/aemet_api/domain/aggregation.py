from collections import defaultdict
from collections.abc import Iterable
from datetime import datetime
from statistics import fmean

from aemet_api.domain.models import AggregatedPoint, Aggregation, Measurement
from aemet_api.domain.timeutils import get_bucket_start


def aggregate(
    measurements: Iterable[Measurement], aggregation: Aggregation
) -> list[AggregatedPoint]:
    buckets: defaultdict[datetime, list[Measurement]] = defaultdict(list)
    for measurement in measurements:
        buckets[get_bucket_start(measurement.timestamp, aggregation)].append(measurement)

    return [
        AggregatedPoint(
            timestamp=start,
            temperature=_mean(m.temperature for m in items),
            pressure=_mean(m.pressure for m in items),
            wind_speed=_mean(m.wind_speed for m in items),
        )
        for start, items in sorted(buckets.items())
    ]


def _mean(values: Iterable[float | None]) -> float | None:
    present = [value for value in values if value is not None]
    return fmean(present) if present else None
