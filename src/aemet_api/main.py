from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from aemet_api.api.routes import router
from aemet_api.core.config import Settings
from aemet_api.core.log import setup_logging
from aemet_api.services.weather import DataNotReadyError, InvalidQueryError, WeatherService
from aemet_api.storage.repository import MeasurementRepository


def invalid_query(_: Request, exc: Exception) -> JSONResponse:
    return JSONResponse(status_code=422, content={"detail": str(exc)})


def data_not_ready(_: Request, exc: Exception) -> JSONResponse:
    return JSONResponse(status_code=503, content={"detail": str(exc)})


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None]:
    settings: Settings = app.state.settings
    engine = create_async_engine(settings.database_url, pool_pre_ping=True)
    app.state.weather_service = WeatherService(
        MeasurementRepository(async_sessionmaker(engine, expire_on_commit=False)),
        stations=settings.stations,
    )
    try:
        yield
    finally:
        await engine.dispose()


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings()
    setup_logging(settings.log_level)

    app = FastAPI(title="AEMET Antarctic Weather API", lifespan=lifespan)
    app.state.settings = settings
    app.include_router(router)
    app.add_exception_handler(InvalidQueryError, invalid_query)
    app.add_exception_handler(DataNotReadyError, data_not_ready)
    return app
