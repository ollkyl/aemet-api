import asyncio
import json
import logging
from datetime import UTC, datetime
from typing import Any

import httpx

from aemet_api.domain.models import Measurement

logger = logging.getLogger(__name__)

DATE_FORMAT = "%Y-%m-%dT%H:%M:%SUTC"
MAX_RETRIES = 3
BACKOFF_SECONDS = 1.0
# the AEMET API spec: files behind the `datos` links are ISO-8859-15
DATA_ENCODING = "iso-8859-15"


class AemetError(Exception):
    pass


class AemetUnavailableError(AemetError):
    pass


class AemetClient:
    def __init__(
        self,
        http: httpx.AsyncClient,
        base_url: str,
        api_key: str,
        pause_seconds: float = 2.0,
        rate_limit_wait_seconds: float = 60.0,
    ) -> None:
        self._http = http
        self._base_url = base_url
        self._api_key = api_key
        self._pause_seconds = pause_seconds
        self._rate_limit_wait_seconds = rate_limit_wait_seconds

    async def fetch_measurements(
        self, station_id: str, start: datetime, end: datetime
    ) -> list[Measurement]:
        # both dates are inclusive, the range can't be longer than 31 days
        url = (
            f"{self._base_url}/antartida/datos"
            f"/fechaini/{start:{DATE_FORMAT}}/fechafin/{end:{DATE_FORMAT}}"
            f"/estacion/{station_id}"
        )
        # AEMET answers with a link to the data file, errors come in `estado`
        envelope = await self._get_json(url, headers={"api_key": self._api_key})
        status = envelope.get("estado")
        if status == 404:  # no data for this range
            return []
        if status == 401:
            raise AemetUnavailableError("AEMET key invalid or expired")
        if status != 200:
            raise AemetError(f"estado={status}: {envelope.get('descripcion')}")

        rows = await self._get_json(envelope["datos"], encoding=DATA_ENCODING)
        if not isinstance(rows, list):  # the link may have expired before the download
            raise AemetUnavailableError(f"unexpected data response: {rows}")
        return [_parse_row(row) for row in rows]

    async def _get_json(
        self, url: str, headers: dict[str, str] | None = None, encoding: str | None = None
    ) -> Any:
        reason = ""
        for attempt in range(MAX_RETRIES + 1):
            # AEMET allows 40 requests per minute
            await asyncio.sleep(self._pause_seconds)
            delay = BACKOFF_SECONDS * 2**attempt
            try:
                response = await self._http.get(url, headers=headers)
            except httpx.TransportError as exc:
                reason = repr(exc)
            else:
                if response.status_code == 401:
                    raise AemetUnavailableError("AEMET key invalid or expired")
                if response.status_code >= 500:
                    reason = f"HTTP {response.status_code}"
                elif response.status_code == 429:
                    reason, delay = "rate limited", self._rate_limit_wait_seconds
                elif response.is_error:
                    raise AemetError(f"HTTP {response.status_code}")
                else:
                    if encoding:
                        response.encoding = encoding
                    body = json.loads(response.text)
                    if not (isinstance(body, dict) and body.get("estado") == 429):
                        return body
                    # AEMET may also return estado 429 inside an HTTP 200 response
                    reason, delay = "rate limited", self._rate_limit_wait_seconds

            if attempt < MAX_RETRIES:
                logger.warning("AEMET request failed (%s), retry in %.0fs", reason, delay)
                await asyncio.sleep(delay)

        raise AemetUnavailableError(reason)


def _parse_row(row: dict[str, Any]) -> Measurement:
    return Measurement(
        station_id=row["identificacion"],
        station_name=row["nombre"],
        timestamp=_parse_time(row["fhora"]),
        temperature=_to_float(row.get("temp")),
        pressure=_to_float(row.get("pres")),
        wind_speed=_to_float(row.get("vel")),
    )


def _parse_time(value: str) -> datetime:
    # AEMET usually adds a UTC offset, a value without one is treated as UTC
    timestamp = datetime.fromisoformat(value)
    if timestamp.tzinfo is None:
        return timestamp.replace(tzinfo=UTC)
    return timestamp.astimezone(UTC)


def _to_float(value: Any) -> float | None:
    # missing values come as the string "NaN"
    if value is None or value == "NaN":
        return None
    return float(value)
