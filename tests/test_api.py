from collections.abc import AsyncIterator
from datetime import UTC, datetime

import httpx
import pytest

from aemet_api.api.routes import get_weather_service
from aemet_api.core.config import Settings
from aemet_api.main import create_app
from aemet_api.services.weather import WeatherService
from tests.fakes import FakeRepository, make_series

# TODO: fields filter, several stations, explicit offsets in start/end, empty result

PARAMS: dict[str, str | list[str]] = {
    "station": "89064",
    "start": "2026-10-25T00:00:00",
    "end": "2026-10-26T00:00:00",
}


@pytest.fixture
async def client() -> AsyncIterator[httpx.AsyncClient]:
    # 25 hours of data starting at Madrid midnight on the day summer time ends
    repository = FakeRepository(make_series(datetime(2026, 10, 24, 22, tzinfo=UTC), 25 * 6))
    service = WeatherService(repository, ["89064"])
    app = create_app(Settings(aemet_api_key="test", database_url="unused", _env_file=None))
    app.dependency_overrides[get_weather_service] = lambda: service
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as http:
        yield http


async def test_hourly_weather(client: httpx.AsyncClient) -> None:
    response = await client.get("/api/v1/weather", params=PARAMS | {"aggregation": "hourly"})

    result = response.json()["results"][0]
    assert result["station"] == "JCI Estacion meteorologica"
    data = result["data"]
    assert len(data) == 25
    assert [p["datetime"] for p in data[2:4]] == [
        "2026-10-25T02:00:00+02:00",
        "2026-10-25T02:00:00+01:00",
    ]


@pytest.mark.parametrize(
    "override",
    [
        {"end": "2026-10-24T00:00:00"},
        {"aggregation": "weekly"},
        {"station": "12345"},
        {"station": ["89064", "89064"]},
    ],
)
async def test_invalid_request(
    client: httpx.AsyncClient, override: dict[str, str | list[str]]
) -> None:
    response = await client.get("/api/v1/weather", params=PARAMS | override)

    assert response.status_code == 422
