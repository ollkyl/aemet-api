# AEMET Antarctic Weather API

An API for retrieving historical weather data from two Antarctic stations specified in the assignment: **89064** — Juan Carlos I and **89070** — Gabriel de Castilla. Data is retrieved from [AEMET OpenData](https://opendata.aemet.es/) and stored in PostgreSQL. The API provides raw measurements at 10-minute intervals or average values aggregated by hour, day, and month. All timestamps and aggregation intervals use the `Europe/Madrid` time zone.

## Running the project

Docker and a free AEMET API key are required: [https://opendata.aemet.es/centrodedescargas/obtencionAPIKey](https://opendata.aemet.es/centrodedescargas/obtencionAPIKey).

```bash
cp .env.example .env        # create the configuration file and set AEMET_API_KEY
docker compose up --build   # start PostgreSQL, API, and worker
```

The worker will start downloading data automatically. Once the initial synchronization is complete, `Sync finished` will appear in the logs.

The service supports downloading the entire available AEMET history (since 1989). By default, data from the last 3 years is downloaded, which takes approximately five minutes. To download the full history, set `SYNC_HISTORY_YEARS=40` in `.env`. The estimated download time is 1.5 hours.

- API documentation: [http://localhost:8000/docs](http://localhost:8000/docs)
- Database: the name, username, and password are taken from `POSTGRES_DB`, `POSTGRES_USER`, and `POSTGRES_PASSWORD` in `.env`. To connect: `docker compose exec db psql -U test -d test`.
- Tests (without Docker; [uv](https://docs.astral.sh/uv/) required): `uv sync && uv run pytest`.

## API

`GET /api/v1/weather`

| Parameter | Description |
|---|---|
| `start`, `end` | Start and end of the period in ISO 8601 format. If no UTC offset is specified, the time is interpreted as Madrid local time. `end` is exclusive, so adjacent requests do not overlap. |
| `station` | Station ID: `89064` or `89070`. Can be specified multiple times: `station=89064&station=89070`. |
| `aggregation` | `none` (default), `hourly`, `daily`, or `monthly`. |
| `fields` | Fields to retrieve: `temperature`, `pressure`, `wind_speed`. Can be specified multiple times. All fields are returned by default. |

### Example request

Retrieve hourly temperature values for the Juan Carlos I station for October 26, 2025 — the day daylight saving time ends:

```http
GET /api/v1/weather?station=89064&start=2025-10-26T00:00:00&end=2025-10-27T00:00:00&aggregation=hourly&fields=temperature
```

Response (5 of 25 records shown):

On this day, clocks move back from 03:00 to 02:00. Therefore, the `02:00` interval occurs twice: first in daylight saving time (`+02:00`), then in standard time (`+01:00`).

```json
{
  "aggregation": "hourly",
  "results": [{
    "station_id": "89064",
    "station": "JCI Estacion meteorologica",
    "data": [
      { "datetime": "2025-10-26T00:00:00+02:00", "temperature": -2.07 },
      { "datetime": "2025-10-26T01:00:00+02:00", "temperature": -2.25 },
      { "datetime": "2025-10-26T02:00:00+02:00", "temperature": -2.25 },
      { "datetime": "2025-10-26T02:00:00+01:00", "temperature": -2.32 },
      { "datetime": "2025-10-26T03:00:00+01:00", "temperature": -2.45 }
    ]
  }]
}
```

Response details:

- `datetime` represents the beginning of the hour, day, or month in Madrid local time.
- For aggregated data, the API returns the average of measurements within the corresponding interval and requested period. Results are rounded to two decimal places.
- Missing values are excluded from average calculations.
- If records exist but all values for a particular field are missing, the API returns `null` for that field.
- If no records exist for an interval, that interval is not included in the response.
- Invalid parameters, an unknown or duplicate station, or an `end` earlier than `start` result in a `422` response.

## How it works

### Architecture

- **Worker** retrieves data from AEMET and stores it in PostgreSQL.
- **API** reads data only from PostgreSQL. User requests do not access AEMET, so API availability does not depend on the external service, and user requests do not consume its request quota.

Stations are stored in the `stations` table, and measurements from both stations in the `weather_observations` table, with timestamps stored in UTC. New stations can be added through `STATIONS` without changing the database schema.

### Synchronization

The worker resumes downloading from the latest saved record for each station. Data is requested in consecutive 30-day windows: AEMET returns no more than 31 days per request. Downloading continues until the current date or until AEMET returns an empty result for the next window. At that point, the current synchronization run ends. On the next run, the worker checks again from the latest saved timestamp to retrieve any newly published AEMET data.

Each successfully downloaded window is saved to the database immediately. If the worker restarts, downloading resumes from the latest saved timestamp. During the initial download, empty windows before the station began operating are skipped.

Retrieving data from AEMET requires two requests: first, AEMET returns a URL for the data file, then the worker downloads the file using that URL. The URL is valid for approximately five minutes.

Synchronization runs once an hour. This interval was chosen based on the assignment, which states that AEMET updates data several times a day. In practice, however, this historical archive endpoint is updated once a year (see the "AEMET data" section for details).

The interval is configurable through `SYNC_INTERVAL_MINUTES` and defaults to `60` minutes. Since the archive is updated once a year, the interval can be increased to `1440` minutes if there is no need to check for new data every hour.

### Error handling

Requests to AEMET are made sequentially, with a 2-second delay between requests, which keeps the worker under AEMET's limit of 40 requests per minute.

- If the request limit is exceeded, the worker waits for 60 seconds.
- For timeouts and `5xx` errors, three retry attempts are made with delays of 1, 2, and 4 seconds.
- If a request still fails after retries, the next synchronization is scheduled in 10 minutes instead of the regular interval.

Main log messages:

| Message | Cause and action |
|---|---|
| `AEMET key invalid or expired` | The key is invalid or has expired (an AEMET API key is valid for 3 months). Obtain a new key and update `AEMET_API_KEY` in `.env`. |
| `rate limited` / `HTTP 5xx` | The request limit has been exceeded or AEMET is temporarily unavailable. The worker retries the request automatically. |
| `unexpected data response` | An error was returned instead of data, for example because the download URL expired. The worker will retry the request during the next synchronization. |
| `Skipping 89064: estado=400` | AEMET rejected the request. Check the station ID in `STATIONS`. |

## AEMET data

An examination of data from both stations for the period from January 2023 to March 2026 showed:

- **Update frequency.** According to AEMET documentation, the archive is updated once a year (`Frecuencia de actualización: Anual`). As of December 2026, the latest available data is dated March 13, 2026, so requests for later periods return an empty `data` array, as expected.
- **Periods without measurements.** Some periods contain records in which all measurement values are missing (`NaN` in the original AEMET data, stored as `NULL` in the database). For example, this occurs at station 89070 from June to August 2024.
- **Missing records.** A gap of 6 hours and 50 minutes was found in the records for station 89070 in December 2025. This was the only such gap found during the period examined.

**More recent data.** AEMET provides operational hourly SYNOP reports for the last 24 hours through the `/api/observacion/convencional/mensajes/tipomensaje/synop` endpoint. The reports include both Antarctic stations: `BAE JUAN CARLOS I` (89064) and `BAE GABRIEL CASTILLA` (89070).

The current version of the service does not use SYNOP reports: they contain hourly data rather than the original 10-minute measurements. The endpoint also keeps only the last 24 hours, so it cannot be used to reconstruct historical data, and returns a single `.tar.gz` archive in BUFR format with reports from all Spanish stations. The current implementation uses the historical `/api/antartida/...` endpoint specified in the assignment.

## Time zones

The API uses `Europe/Madrid`, regardless of the server's or user's time zone. Daylight saving time transitions are handled using the IANA time zone database.

Timestamps are stored in UTC, while aggregation interval boundaries are calculated using Madrid local time. Therefore, the day when clocks move back contains 25 hours (`02:00+02:00` and `02:00+01:00`), while the day when clocks move forward contains 23 hours.

For input parameters:

- Timestamps with an explicit UTC offset are interpreted using the specified offset, regardless of the Madrid time zone.
- Timestamps without an offset are interpreted as Madrid local time.
- If local time is ambiguous or does not exist due to a clock transition, the offset in effect before the transition is used.

## Configuration

`.env.example` contains the required AEMET key, the initial download period, and the PostgreSQL credentials. Other parameters can be added to `.env` if the default values need to be changed.

| Variable | Default | Description |
|---|---|---|
| `AEMET_API_KEY` | — | AEMET API key. Required. |
| `DATABASE_URL` | — | PostgreSQL connection URL. Built in `docker-compose.yml` from the `POSTGRES_*` variables. |
| `STATIONS` | `["89064", "89070"]` | Station IDs in JSON format. |
| `SYNC_HISTORY_YEARS` | `3` | Initial download period in years. Applies only to an empty database. To load earlier data into an already populated database, it must be recreated: `docker compose down -v`. This command deletes all PostgreSQL data. |
| `SYNC_INTERVAL_MINUTES` | `60` | Interval between synchronization runs in minutes. |
| `SYNC_RETRY_MINUTES` | `10` | Retry interval after an AEMET error, in minutes. |
| `LOG_LEVEL` | `INFO` | Logging level. |

## Future improvements

- **Preliminary data from SYNOP.** The worker could download operational reports from Antarctic stations once an hour and store them in a separate table. After the historical archive is published, these reports could be compared with the archived 10-minute measurements, keeping both sources separate. This would make recent hourly data available with an approximately one-hour delay without mixing it with historical measurements.
- **Precomputed aggregates.** Currently, average values are calculated from the original 10-minute measurements for every request. For example, a `monthly` request covering 37 years (the Juan Carlos I history since 1989) reads approximately 2 million rows. If precomputed averages were stored in separate tables, the same request would need to read only 444 rows. Since published historical AEMET data does not change, the worker could recalculate only the intervals affected by new measurements.
- **Pagination.** With `aggregation=none`, requests covering long periods return a large amount of data: approximately 52,000 records per station per year. Pagination would allow retrieving the data in smaller batches.
- **Database migrations.** Tables are currently created using `create_all`. As the project evolves, it would be better to switch to Alembic to manage schema changes without recreating the database.
- **Integration tests.** Current tests use in-memory storage instead of PostgreSQL. Tests against a real database would make it possible to verify queries and data persistence in conditions closer to production. Additional testing ideas are described in the `TODO` comments in the test files.
- **Separate worker scheduling.** The worker currently runs as a continuously running process and manages synchronization intervals itself. An alternative would be to schedule it using cron or Kubernetes CronJob.
- **Metrics and monitoring.** It would be useful to track database lag relative to AEMET, the number of download errors, and API response times. This would help detect synchronization and performance issues more quickly.
- **Handling gaps longer than 30 days.** No such gaps were found in the examined data, but they are theoretically possible and could cause synchronization to stop. This case should be handled separately.
- **RSS-based synchronization.** For AEMET endpoints that provide RSS feeds, updates could be tracked through RSS instead of periodic requests. The Antarctic archive does not provide such a feed.