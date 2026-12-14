from collections.abc import Sequence
from datetime import datetime
from typing import Protocol

from aemet_api.domain.aggregation import aggregate
from aemet_api.domain.models import Aggregation, Measurement, StationSeries


class InvalidQueryError(ValueError):
    pass


class MeasurementReader(Protocol):
    async def get_measurements(
        self, station_id: str, start: datetime, end: datetime
    ) -> list[Measurement]: ...

    async def station_name(self, station_id: str) -> str | None: ...


class WeatherService:
    def __init__(self, repository: MeasurementReader, stations: Sequence[str]) -> None:
        self._repository = repository
        self._stations = stations

    async def get_series(
        self, station_ids: Sequence[str], start: datetime, end: datetime, aggregation: Aggregation
    ) -> list[StationSeries]:
        unknown = [s for s in station_ids if s not in self._stations]
        if unknown:
            raise InvalidQueryError(f"Unknown station: {', '.join(unknown)}")

        result = []
        for station_id in station_ids:
            measurements = await self._repository.get_measurements(station_id, start, end)
            name = await self._repository.station_name(station_id) or station_id
            result.append(StationSeries(station_id, name, aggregate(measurements, aggregation)))
        return result
