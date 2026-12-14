from collections.abc import Sequence
from dataclasses import asdict
from datetime import datetime
from itertools import batched

from sqlalchemy import DateTime, String, func, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from aemet_api.domain.models import Measurement


class Base(DeclarativeBase):
    pass


class MeasurementRow(Base):
    __tablename__ = "measurements"

    station_id: Mapped[str] = mapped_column(String(16), primary_key=True)
    timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), primary_key=True)
    station_name: Mapped[str] = mapped_column(String(128))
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
            select(MeasurementRow)
            .where(
                MeasurementRow.station_id == station_id,
                MeasurementRow.timestamp >= start,
                MeasurementRow.timestamp < end,
            )
            .order_by(MeasurementRow.timestamp)
        )
        async with self._sessions() as session:
            rows = await session.scalars(query)
            return [
                Measurement(
                    row.station_id,
                    row.station_name,
                    row.timestamp,
                    row.temperature,
                    row.pressure,
                    row.wind_speed,
                )
                for row in rows
            ]

    async def latest_timestamp(self, station_id: str) -> datetime | None:
        query = select(func.max(MeasurementRow.timestamp)).where(
            MeasurementRow.station_id == station_id
        )
        async with self._sessions() as session:
            latest: datetime | None = await session.scalar(query)
            return latest

    async def station_name(self, station_id: str) -> str | None:
        query = (
            select(MeasurementRow.station_name)
            .where(MeasurementRow.station_id == station_id)
            .order_by(MeasurementRow.timestamp.desc())
            .limit(1)
        )
        async with self._sessions() as session:
            name: str | None = await session.scalar(query)
            return name

    async def save_measurements(self, measurements: Sequence[Measurement]) -> None:
        async with self._sessions.begin() as session:
            # keeps each INSERT under the PostgreSQL bind parameter limit
            for batch in batched(measurements, 1000, strict=False):
                stmt = insert(MeasurementRow).values([asdict(m) for m in batch])
                # the cursor fetches the last stored row again, it doesn't change
                await session.execute(stmt.on_conflict_do_nothing())
