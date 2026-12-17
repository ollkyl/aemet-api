import json
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest
import respx

from aemet_api.clients import aemet
from aemet_api.clients.aemet import (
    MAX_RETRIES,
    AemetClient,
    AemetError,
    AemetUnavailableError,
    _parse_time,
)
from aemet_api.domain.models import Measurement

URL = (
    "https://aemet.test/antartida/datos/fechaini/2026-01-01T00:00:00UTC"
    "/fechafin/2026-01-31T23:59:59UTC/estacion/89070"
)
DATA_URL = "https://aemet.test/data"
# a piece of a real response for Gabriel de Castilla, with "NaN" gaps
ROWS = json.loads((Path(__file__).parent / "fixtures/aemet_sample.json").read_text("utf-8"))
ENVELOPE = {"estado": 200, "datos": DATA_URL}


@pytest.fixture(autouse=True)
def no_backoff(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(aemet, "BACKOFF_SECONDS", 0.0)


async def fetch() -> list[Measurement]:
    async with httpx.AsyncClient() as http:
        client = AemetClient(
            http, "https://aemet.test", "key", pause_seconds=0, rate_limit_wait_seconds=0
        )
        return await client.fetch_measurements(
            "89070", datetime(2026, 1, 1, tzinfo=UTC), datetime(2026, 1, 31, 23, 59, 59, tzinfo=UTC)
        )


@respx.mock
async def test_fetch_measurements() -> None:
    respx.get(URL).respond(json=ENVELOPE)
    respx.get(DATA_URL).respond(json=ROWS)

    measurements = await fetch()

    assert len(measurements) == len(ROWS)
    assert measurements[0] == Measurement(
        "89070",
        "GdC Estacion meteorologica",
        datetime(2026, 1, 10, 11, 40, tzinfo=UTC),
        1.8,
        1000.8,
        4.4,
    )
    assert measurements[3].temperature is None


@respx.mock
async def test_rate_limit_is_retried() -> None:
    route = respx.get(URL)
    route.side_effect = [
        httpx.Response(429),
        httpx.Response(200, json=ENVELOPE),
    ]
    respx.get(DATA_URL).respond(json=ROWS)

    assert await fetch()
    assert route.call_count == 2


def test_time_without_offset_is_utc() -> None:
    assert _parse_time("2018-06-25T00:00:00") == datetime(2018, 6, 25, tzinfo=UTC)


@respx.mock
async def test_data_file_is_decoded_as_iso_8859_15() -> None:
    row = {**ROWS[0], "nombre": "GdC Estación meteorológica"}
    body = json.dumps([row], ensure_ascii=False).encode("iso-8859-15")
    respx.get(URL).respond(json=ENVELOPE)
    respx.get(DATA_URL).respond(content=body)

    measurements = await fetch()

    assert measurements[0].station_name == "GdC Estación meteorológica"


@respx.mock
async def test_no_data_returns_empty_list() -> None:
    respx.get(URL).respond(
        json={"descripcion": "No hay datos que satisfagan esos criterios", "estado": 404}
    )

    assert await fetch() == []


@pytest.mark.parametrize(
    "first_response",
    [
        httpx.Response(503),
        # AEMET also reports the limit inside an HTTP 200 response
        httpx.Response(200, json={"descripcion": "Límite de peticiones", "estado": 429}),
    ],
)
async def test_temporary_error_is_retried(first_response: httpx.Response) -> None:
    with respx.mock:
        route = respx.get(URL)
        route.side_effect = [first_response, httpx.Response(200, json=ENVELOPE)]
        respx.get(DATA_URL).respond(json=ROWS)

        assert await fetch()
        assert route.call_count == 2


@respx.mock
async def test_network_error_is_retried() -> None:
    route = respx.get(URL)
    route.side_effect = [
        httpx.ConnectError("connection refused"),
        httpx.Response(200, json=ENVELOPE),
    ]
    respx.get(DATA_URL).respond(json=ROWS)

    assert await fetch()
    assert route.call_count == 2


@respx.mock
async def test_gives_up_after_retries() -> None:
    route = respx.get(URL).respond(503)

    with pytest.raises(AemetUnavailableError, match="HTTP 503"):
        await fetch()
    assert route.call_count == MAX_RETRIES + 1


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(401),
        httpx.Response(200, json={"descripcion": "La API Key ha expirado", "estado": 401}),
    ],
)
async def test_invalid_key_is_not_retried(response: httpx.Response) -> None:
    with respx.mock:
        route = respx.get(URL).mock(return_value=response)

        with pytest.raises(AemetUnavailableError, match="key"):
            await fetch()
        assert route.call_count == 1


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(403),
        httpx.Response(
            200,
            json={"descripcion": "El rango de fechas no puede ser superior a 1 mes", "estado": 400},
        ),
    ],
)
async def test_rejected_request_is_not_retried(response: httpx.Response) -> None:
    with respx.mock:
        route = respx.get(URL).mock(return_value=response)

        with pytest.raises(AemetError) as error:
            await fetch()
        # not "unavailable": the worker skips the station instead of stopping
        assert not isinstance(error.value, AemetUnavailableError)
        assert route.call_count == 1


@respx.mock
async def test_expired_data_link() -> None:
    respx.get(URL).respond(json=ENVELOPE)
    respx.get(DATA_URL).respond(json={"descripcion": "datos expirados", "estado": 404})

    with pytest.raises(AemetUnavailableError, match="unexpected data response"):
        await fetch()
