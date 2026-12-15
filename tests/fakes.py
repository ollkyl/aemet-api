from collections.abc import Sequence
from datetime import datetime, timedelta

from aemet_api.domain.models import Measurement


def make_series(first: datetime, count: int, station_id: str = "89064") -> list[Measurement]:
    return [
        Measurement(
            station_id,
            "JCI Estacion meteorologica",
            first + timedelta(minutes=10 * i),
            float(i),
            1000.0,
            5.0,
        )
        for i in range(count)
    ]


class FakeRepository:
    def __init__(self, measurements: Sequence[Measurement] = ()) -> None:
        self.rows = {(m.station_id, m.timestamp): m for m in measurements}

    async def get_measurements(
        self, station_id: str, start: datetime, end: datetime
    ) -> list[Measurement]:
        return sorted(
            (m for (sid, ts), m in self.rows.items() if sid == station_id and start <= ts < end),
            key=lambda m: m.timestamp,
        )

    async def station_name(self, station_id: str) -> str | None:
        rows = [m for (sid, _), m in sorted(self.rows.items()) if sid == station_id]
        return rows[-1].station_name if rows else None

    async def latest_timestamp(self, station_id: str) -> datetime | None:
        return max((ts for sid, ts in self.rows if sid == station_id), default=None)

    async def save_measurements(self, measurements: Sequence[Measurement]) -> None:
        self.rows.update({(m.station_id, m.timestamp): m for m in measurements})
