from collections.abc import AsyncIterator
from datetime import UTC, datetime

import httpx
import pytest

from aemet_api.api.routes import get_weather_service
from aemet_api.core.config import Settings
from aemet_api.main import create_app
from aemet_api.services.weather import WeatherService
from tests.fakes import FakeRepository, make_series

PARAMS: dict[str, str | list[str]] = {
    "station": "89064",
    "start": "2026-10-25T00:00:00",
    "end": "2026-10-26T00:00:00",
}


@pytest.fixture
def repository() -> FakeRepository:
    # 25 hours of data starting at Madrid midnight on the day summer time ends
    first = datetime(2026, 10, 24, 22, tzinfo=UTC)
    return FakeRepository(make_series(first, 25 * 6, "89064") + make_series(first, 25 * 6, "89070"))


@pytest.fixture
async def client(repository: FakeRepository) -> AsyncIterator[httpx.AsyncClient]:
    service = WeatherService(repository, ["89064", "89070"])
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


async def test_all_fields_by_default(client: httpx.AsyncClient) -> None:
    response = await client.get("/api/v1/weather", params=PARAMS)

    point = response.json()["results"][0]["data"][0]
    assert set(point) == {"datetime", "temperature", "pressure", "wind_speed"}


async def test_fields_filter(client: httpx.AsyncClient) -> None:
    params = PARAMS | {"fields": ["temperature", "wind_speed"]}

    response = await client.get("/api/v1/weather", params=params)

    point = response.json()["results"][0]["data"][0]
    assert set(point) == {"datetime", "temperature", "wind_speed"}


async def test_several_stations(client: httpx.AsyncClient) -> None:
    params = PARAMS | {"station": ["89064", "89070"], "aggregation": "daily"}

    response = await client.get("/api/v1/weather", params=params)

    results = response.json()["results"]
    assert [r["station_id"] for r in results] == ["89064", "89070"]
    assert all(len(r["data"]) == 1 for r in results)


@pytest.mark.parametrize(
    "start",
    ["2026-10-24T22:00:00Z", "2026-10-25T07:00:00+09:00", "2026-10-25T00:00:00"],
)
async def test_start_with_or_without_offset(client: httpx.AsyncClient, start: str) -> None:
    # the same instant: Madrid midnight, summer time
    params = PARAMS | {"start": start, "end": "2026-10-25T00:30:00"}

    response = await client.get("/api/v1/weather", params=params)

    data = response.json()["results"][0]["data"]
    assert [p["datetime"] for p in data] == [
        "2026-10-25T00:00:00+02:00",
        "2026-10-25T00:10:00+02:00",
        "2026-10-25T00:20:00+02:00",
    ]


async def test_period_still_loading(client: httpx.AsyncClient, repository: FakeRepository) -> None:
    repository.loading.add("89064")

    loaded = await client.get("/api/v1/weather", params=PARAMS | {"end": "2026-10-25T12:00:00"})
    not_loaded = await client.get("/api/v1/weather", params=PARAMS)

    assert loaded.status_code == 200
    assert not_loaded.status_code == 503


async def test_status(client: httpx.AsyncClient, repository: FakeRepository) -> None:
    repository.loading.add("89064")

    response = await client.get("/api/v1/status")

    assert [s["loading"] for s in response.json()] == [True, False]
