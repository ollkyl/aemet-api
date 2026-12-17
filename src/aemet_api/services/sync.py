import logging
from collections.abc import Callable, Sequence
from datetime import UTC, datetime, timedelta
from typing import Protocol

from aemet_api.clients.aemet import AemetError, AemetUnavailableError
from aemet_api.domain.models import Measurement

logger = logging.getLogger(__name__)

# AEMET accepts at most 31 days per request
WINDOW = timedelta(days=30)


class Source(Protocol):
    async def fetch_measurements(
        self, station_id: str, start: datetime, end: datetime
    ) -> list[Measurement]: ...


class MeasurementStore(Protocol):
    async def latest_timestamp(self, station_id: str) -> datetime | None: ...

    async def save_measurements(self, measurements: Sequence[Measurement]) -> None: ...

    async def mark_loaded(self, station_id: str, at: datetime) -> None: ...


class Syncer:
    """Continues from the last stored measurement of each station.

    AEMET publishes data in batches and in order, with a row every 10 minutes even when a
    station is down (values are "NaN"), so an empty window means there is no newer data yet.
    """

    def __init__(
        self,
        source: Source,
        store: MeasurementStore,
        stations: Sequence[str],
        history_years: int,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._source = source
        self._store = store
        self._stations = stations
        self._history_years = history_years
        self._clock = clock

    async def run_once(self) -> None:
        now = self._clock()
        for station_id in self._stations:
            try:
                await self._sync_station(station_id, now)
            except AemetUnavailableError:
                raise  # no point going on, the next run will continue
            except AemetError as exc:
                logger.error("Skipping %s: %s", station_id, exc)

    async def _sync_station(self, station_id: str, now: datetime) -> None:
        start = await self._store.latest_timestamp(station_id)
        first_load = start is None
        if start is None:
            start = datetime(now.year - self._history_years, now.month, 1, tzinfo=UTC)

        while start < now:
            end = min(start + WINDOW, now)
            measurements = await self._source.fetch_measurements(station_id, start, end)
            # the start is inclusive, so the last stored row comes back again
            latest = max((m.timestamp for m in measurements), default=start)
            if latest <= start:
                if not first_load:
                    break
                # the station may have started recording later than the history start
                start = end
                continue
            await self._store.save_measurements(measurements)
            logger.info(
                "Synced %s: %d rows up to %s", station_id, len(measurements), latest.isoformat()
            )
            start = latest
            first_load = False

        # loaded_at is set once, on the first run that reaches the present
        await self._store.mark_loaded(station_id, now)
