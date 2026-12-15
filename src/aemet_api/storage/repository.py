from collections.abc import Sequence
from datetime import datetime
from itertools import batched

from sqlalchemy import DateTime, ForeignKey, Text, func, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from aemet_api.domain.models import Measurement


class Base(DeclarativeBase):
    pass


class Station(Base):
    __tablename__ = "stations"

    station_id: Mapped[str] = mapped_column(Text, primary_key=True)
    name: Mapped[str] = mapped_column(Text)


class WeatherObservation(Base):
    __tablename__ = "weather_observations"

    station_id: Mapped[str] = mapped_column(Text, ForeignKey(Station.station_id), primary_key=True)
    timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), primary_key=True)
    temperature: Mapped[float | None]
    pressure: Mapped[float | None]
    wind_speed: Mapped[float | None]


async def create_schema(engine: AsyncEngine) -> None:
    async with engine.begin() as connection:
        # api and worker start together, the lock keeps them from racing
        await connection.execute(text("SELECT pg_advisory_xact_lock(1)"))
        await connection.run_sync(Base.metadata.create_all)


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
