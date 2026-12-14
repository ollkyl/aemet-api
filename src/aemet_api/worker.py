import asyncio
import logging

import httpx
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from aemet_api.clients.aemet import AemetClient, AemetUnavailableError
from aemet_api.core.config import Settings
from aemet_api.core.log import setup_logging
from aemet_api.services.sync import Syncer
from aemet_api.storage.repository import MeasurementRepository, create_schema

logger = logging.getLogger(__name__)


async def run() -> None:
    settings = Settings()
    setup_logging(settings.log_level)

    engine = create_async_engine(settings.database_url, pool_pre_ping=True)
    await create_schema(engine)

    async with httpx.AsyncClient(timeout=30) as http:
        syncer = Syncer(
            AemetClient(http, settings.aemet_base_url, settings.aemet_api_key.get_secret_value()),
            MeasurementRepository(async_sessionmaker(engine, expire_on_commit=False)),
            settings.stations,
            settings.sync_history_years,
        )
        while True:
            try:
                await syncer.run_once()
                logger.info("Sync finished")
                delay = settings.sync_interval_minutes
            except AemetUnavailableError as exc:
                # don't wait the full interval, a new batch may be waiting
                delay = settings.sync_retry_minutes
                logger.warning("AEMET unavailable (%s), retry in %d min", exc, delay)
            await asyncio.sleep(delay * 60)


if __name__ == "__main__":
    asyncio.run(run())
