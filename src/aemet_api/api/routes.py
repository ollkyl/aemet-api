from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request

from aemet_api.api.schemas import DataPoint, StationResult, WeatherQuery, WeatherResponse
from aemet_api.domain.timeutils import to_madrid_time
from aemet_api.services.weather import WeatherService

router = APIRouter()


def get_weather_service(request: Request) -> WeatherService:
    service: WeatherService = request.app.state.weather_service
    return service


@router.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


# exclude_unset drops fields that weren't requested, requested ones stay even if null
@router.get("/api/v1/weather", response_model_exclude_unset=True)
async def get_weather(
    query: Annotated[WeatherQuery, Query()],
    service: Annotated[WeatherService, Depends(get_weather_service)],
) -> WeatherResponse:
    series = await service.get_series(query.station, query.start, query.end, query.aggregation)
    return WeatherResponse(
        aggregation=query.aggregation,
        results=[
            StationResult(
                station_id=s.station_id,
                station=s.station_name,
                data=[
                    DataPoint(
                        timestamp=to_madrid_time(p.timestamp),
                        **{f: _round(getattr(p, f)) for f in query.fields},
                    )
                    for p in s.points
                ],
            )
            for s in series
        ],
    )


def _round(value: float | None) -> float | None:
    return None if value is None else round(value, 2)
