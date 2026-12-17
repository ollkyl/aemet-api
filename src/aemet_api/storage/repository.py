from collections.abc import Sequence
from datetime import datetime
from itertools import batched

from sqlalchemy import DateTime, ForeignKey, Text, func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from aemet_api.domain.models import Measurement, StationStatus


class Base(DeclarativeBase):
    pass


class Station(Base):
    __tablename__ = "stations"

    station_id: Mapped[str] = mapped_column(Text, primary_key=True)
    name: Mapped[str] = mapped_column(Text)
    # set once, when the first download of the station reaches the present
    loaded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class WeatherObservation(Base):
    __tablename__ = "weather_observations"

    station_id: Mapped[str] = mapped_column(Text, ForeignKey(Station.station_id), primary_key=True)
    timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), primary_key=True)
    temperature: Mapped[float | None]
    pressure: Mapped[float | None]
    wind_speed: Mapped[float | None]


class MeasurementRepository:
    def __init__(self, sessions: async_sessionmaker[AsyncSession]) -> None:
        self._sessions = sessions

    async def get_measurements(
        self, station_id: str, start: datetime, end: datetime
    ) -> list[Measurement]:
        query = (
            select(WeatherObservation, Station.name)
            .join(Station)
            .where(
                WeatherObservation.station_id == station_id,
                WeatherObservation.timestamp >= start,
                WeatherObservation.timestamp < end,
            )
            .order_by(WeatherObservation.timestamp)
        )
        async with self._sessions() as session:
            rows = await session.execute(query)

        measurements = []
        for observation, name in rows:
            measurement = Measurement(
                station_id=observation.station_id,
                station_name=name,
                timestamp=observation.timestamp,
                temperature=observation.temperature,
                pressure=observation.pressure,
                wind_speed=observation.wind_speed,
            )
            measurements.append(measurement)
        return measurements

    async def latest_timestamp(self, station_id: str) -> datetime | None:
        query = select(func.max(WeatherObservation.timestamp)).where(
            WeatherObservation.station_id == station_id
        )
        async with self._sessions() as session:
            latest: datetime | None = await session.scalar(query)
        return latest

    async def station_name(self, station_id: str) -> str | None:
        query = select(Station.name).where(Station.station_id == station_id)
        async with self._sessions() as session:
            name: str | None = await session.scalar(query)
        return name

    async def station_status(self, station_id: str) -> StationStatus:
        query = (
            select(
                Station.name,
                Station.loaded_at,
                func.min(WeatherObservation.timestamp),
                func.max(WeatherObservation.timestamp),
            )
            .join(WeatherObservation)
            .where(Station.station_id == station_id)
            .group_by(Station.name, Station.loaded_at)
        )
        async with self._sessions() as session:
            row = (await session.execute(query)).one_or_none()

        if row is None:  # nothing stored yet
            return StationStatus(station_id, station_id, None, None, loading=True)
        name, loaded_at, loaded_from, loaded_until = row
        return StationStatus(station_id, name, loaded_from, loaded_until, loading=loaded_at is None)

    async def mark_loaded(self, station_id: str, at: datetime) -> None:
        query = (
            update(Station)
            .where(Station.station_id == station_id, Station.loaded_at.is_(None))
            .values(loaded_at=at)
        )
        async with self._sessions.begin() as session:
            await session.execute(query)

    async def save_measurements(self, measurements: Sequence[Measurement]) -> None:
        if not measurements:
            return

        names = {m.station_id: m.station_name for m in measurements}
        stations = insert(Station).values(
            [{"station_id": station_id, "name": name} for station_id, name in names.items()]
        )
        # AEMET may rename a station, keep the latest name
        stations = stations.on_conflict_do_update(
            index_elements=[Station.station_id], set_={"name": stations.excluded.name}
        )

        async with self._sessions.begin() as session:
            await session.execute(stations)
            # keeps each INSERT under the PostgreSQL bind parameter limit
            for batch in batched(measurements, 1000, strict=False):
                observations = insert(WeatherObservation).values(
                    [_to_observation(m) for m in batch]
                )
                # the cursor fetches the last stored row again, it doesn't change
                await session.execute(observations.on_conflict_do_nothing())


def _to_observation(measurement: Measurement) -> dict[str, object]:
    return {
        "station_id": measurement.station_id,
        "timestamp": measurement.timestamp,
        "temperature": measurement.temperature,
        "pressure": measurement.pressure,
        "wind_speed": measurement.wind_speed,
    }
