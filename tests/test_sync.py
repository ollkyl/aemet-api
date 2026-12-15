from datetime import UTC, datetime, timedelta

from aemet_api.domain.models import Measurement
from aemet_api.services.sync import Syncer
from tests.fakes import FakeRepository, make_series

# TODO: AEMET down stops the run, a failed station is skipped, several stations

DAY = 144  # rows per day, one every 10 minutes


class FakeSource:
    def __init__(self, measurements: list[Measurement]) -> None:
        self.measurements = measurements
        self.calls: list[datetime] = []

    async def fetch_measurements(
        self, station_id: str, start: datetime, end: datetime
    ) -> list[Measurement]:
        self.calls.append(start)
        return [m for m in self.measurements if start <= m.timestamp <= end]


async def test_loads_history_and_continues_from_last_row() -> None:
    # like the last AEMET batch: December to mid-March
    source = FakeSource(make_series(datetime(2025, 12, 1, tzinfo=UTC), 103 * DAY))
    repository = FakeRepository()
    now = datetime(2026, 12, 13, tzinfo=UTC)
    syncer = Syncer(source, repository, ["89064"], history_years=1, clock=lambda: now)

    await syncer.run_once()
    assert len(repository.rows) == 103 * DAY

    source.calls.clear()
    await syncer.run_once()
    assert source.calls == [source.measurements[-1].timestamp]


async def test_gap_shorter_than_window_is_skipped() -> None:
    first = make_series(datetime(2026, 1, 1, tzinfo=UTC), DAY)
    after_gap = make_series(first[-1].timestamp + timedelta(days=20), DAY)
    source = FakeSource(first + after_gap)
    repository = FakeRepository(first)
    now = datetime(2026, 12, 13, tzinfo=UTC)

    await Syncer(source, repository, ["89064"], history_years=1, clock=lambda: now).run_once()

    assert len(repository.rows) == 2 * DAY


async def test_first_load_skips_windows_before_station_data() -> None:
    source = FakeSource(make_series(datetime(2026, 6, 1, tzinfo=UTC), DAY))
    repository = FakeRepository()
    now = datetime(2026, 12, 13, tzinfo=UTC)

    await Syncer(source, repository, ["89064"], history_years=3, clock=lambda: now).run_once()

    assert len(repository.rows) == DAY
