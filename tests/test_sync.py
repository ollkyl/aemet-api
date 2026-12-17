from datetime import UTC, date, datetime, timedelta

import pytest

from aemet_api.clients.aemet import AemetError, AemetUnavailableError
from aemet_api.domain.models import Measurement
from aemet_api.services.sync import Syncer
from tests.fakes import FakeRepository, make_series

DAY = 144  # rows per day, one every 10 minutes
NOW = datetime(2026, 12, 13, tzinfo=UTC)
START = date(2025, 12, 1)


class FakeSource:
    def __init__(
        self, measurements: list[Measurement], errors: dict[str, AemetError] | None = None
    ) -> None:
        self.measurements = measurements
        self.errors = errors or {}
        self.calls: list[datetime] = []

    async def fetch_measurements(
        self, station_id: str, start: datetime, end: datetime
    ) -> list[Measurement]:
        self.calls.append(start)
        if station_id in self.errors:
            raise self.errors[station_id]
        return [
            m
            for m in self.measurements
            if m.station_id == station_id and start <= m.timestamp <= end
        ]


def two_stations() -> list[Measurement]:
    first = datetime(2026, 6, 1, tzinfo=UTC)
    return make_series(first, DAY, "89064") + make_series(first, DAY, "89070")


async def test_loads_history_and_continues_from_last_row() -> None:
    # like the last AEMET batch: December to mid-March
    source = FakeSource(make_series(datetime(2025, 12, 1, tzinfo=UTC), 103 * DAY))
    repository = FakeRepository()
    repository.loading.add("89064")
    now = datetime(2026, 12, 13, tzinfo=UTC)
    syncer = Syncer(source, repository, ["89064"], start_date=START, clock=lambda: now)

    await syncer.run_once()
    assert len(repository.rows) == 103 * DAY
    assert not repository.loading

    source.calls.clear()
    await syncer.run_once()
    assert source.calls == [source.measurements[-1].timestamp]


async def test_gap_shorter_than_window_is_skipped() -> None:
    first = make_series(datetime(2026, 1, 1, tzinfo=UTC), DAY)
    after_gap = make_series(first[-1].timestamp + timedelta(days=20), DAY)
    source = FakeSource(first + after_gap)
    repository = FakeRepository(first)
    now = datetime(2026, 12, 13, tzinfo=UTC)

    await Syncer(source, repository, ["89064"], start_date=START, clock=lambda: now).run_once()

    assert len(repository.rows) == 2 * DAY


async def test_first_load_skips_windows_before_station_data() -> None:
    source = FakeSource(make_series(datetime(2026, 6, 1, tzinfo=UTC), DAY))
    repository = FakeRepository()
    now = datetime(2026, 12, 13, tzinfo=UTC)

    await Syncer(
        source, repository, ["89064"], start_date=date(2023, 12, 1), clock=lambda: now
    ).run_once()

    assert len(repository.rows) == DAY


async def test_syncs_every_station() -> None:
    repository = FakeRepository()

    await Syncer(
        FakeSource(two_stations()), repository, ["89064", "89070"], START, clock=lambda: NOW
    ).run_once()

    assert {station_id for station_id, _ in repository.rows} == {"89064", "89070"}


async def test_rejected_station_is_skipped() -> None:
    source = FakeSource(two_stations(), errors={"89064": AemetError("estado=403")})
    repository = FakeRepository()

    await Syncer(source, repository, ["89064", "89070"], START, clock=lambda: NOW).run_once()

    assert {station_id for station_id, _ in repository.rows} == {"89070"}


async def test_aemet_down_stops_the_run() -> None:
    source = FakeSource(two_stations(), errors={"89064": AemetUnavailableError("HTTP 503")})
    repository = FakeRepository()
    syncer = Syncer(source, repository, ["89064", "89070"], START, clock=lambda: NOW)

    with pytest.raises(AemetUnavailableError):
        await syncer.run_once()

    # the second station isn't tried, it would hit the same outage
    assert len(source.calls) == 1
    assert not repository.rows
