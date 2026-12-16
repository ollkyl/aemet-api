import json
from datetime import UTC, datetime
from pathlib import Path

import httpx
import respx

from aemet_api.clients.aemet import AemetClient, _parse_time
from aemet_api.domain.models import Measurement

# TODO: 404 -> empty list, giving up after max_retries, non-retryable errors,
# 401 stops the sync, estado 429 in the body is retried

URL = (
    "https://aemet.test/antartida/datos/fechaini/2026-01-01T00:00:00UTC"
    "/fechafin/2026-01-31T23:59:59UTC/estacion/89070"
)
DATA_URL = "https://aemet.test/data"
# a piece of a real response for Gabriel de Castilla, with "NaN" gaps
ROWS = json.loads((Path(__file__).parent / "fixtures/aemet_sample.json").read_text("utf-8"))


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
    respx.get(URL).respond(json={"estado": 200, "datos": DATA_URL})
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
        httpx.Response(200, json={"estado": 200, "datos": DATA_URL}),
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
    respx.get(URL).respond(json={"estado": 200, "datos": DATA_URL})
    respx.get(DATA_URL).respond(content=body)

    measurements = await fetch()

    assert measurements[0].station_name == "GdC Estación meteorológica"
