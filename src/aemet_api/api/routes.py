from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request

from aemet_api.api.schemas import DataPoint, StationResult, WeatherQuery, WeatherResponse
from aemet_api.domain.models import StationSeries, WeatherField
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
    results = [_to_station_result(s, query.fields) for s in series]
    return WeatherResponse(aggregation=query.aggregation, results=results)


def _to_station_result(series: StationSeries, fields: list[WeatherField]) -> StationResult:
    data = []
    for point in series.points:
        values = {field: getattr(point, field) for field in fields}
        data.append(DataPoint(timestamp=to_madrid_time(point.timestamp), **values))
    return StationResult(station_id=series.station_id, station=series.station_name, data=data)
