# AEMET Antarctic Weather API

An API for retrieving historical weather data from two Antarctic stations specified in the assignment: **89064** — Juan Carlos I and **89070** — Gabriel de Castilla. Data is retrieved from [AEMET OpenData](https://opendata.aemet.es/) and stored in PostgreSQL. The API provides raw measurements at 10-minute intervals or average values aggregated by hour, day, and month. All timestamps and aggregation intervals use the `Europe/Madrid` time zone.

## Running the project

Docker and a free AEMET API key are required: [https://opendata.aemet.es/centrodedescargas/obtencionAPIKey](https://opendata.aemet.es/centrodedescargas/obtencionAPIKey).

```bash
cp .env.example .env        # create the configuration file and set AEMET_API_KEY
docker compose up --build   # start PostgreSQL, migrations, API, worker, and frontend
```

The worker starts downloading data automatically. While the initial download is in progress, the web page displays the progress for each station. When the download is complete, `Sync finished` will appear in the worker logs.

The service can download the entire available AEMET history (since 1989). The download start date is configured in `.env`: by default, `SYNC_START_DATE=2025-01-01`, which takes a few minutes to download. To download the full history, set `SYNC_START_DATE=1989-01-01`. This takes approximately 1.5 hours.

The start date is applied only when the database is empty. If data already exists, the worker resumes from the latest saved measurement. To load data starting from an earlier date, the database must be recreated: `docker compose down -v`.

- Web page: [http://localhost:3000](http://localhost:3000)
- API documentation: [http://localhost:8000/docs](http://localhost:8000/docs)
- Database: the database name, username, and password are taken from `POSTGRES_DB`, `POSTGRES_USER`, and `POSTGRES_PASSWORD` in `.env`. To connect: `docker compose exec db psql -U test -d test`.
- Tests (without Docker; [uv](https://docs.astral.sh/uv/) required): `uv sync && uv run pytest`. GitHub Actions runs ruff, ty, tests, the frontend build and Docker image builds on pushes to `main` and on pull requests.

## API

`GET /api/v1/weather`

| Parameter | Description |
|---|---|
| `start`, `end` | Start and end of the period in ISO 8601 format. Times without a UTC offset are interpreted as Madrid local time. `end` is exclusive, so adjacent requests do not overlap. |
| `station` | Station ID: `89064` or `89070`. Can be specified multiple times: `station=89064&station=89070`. |
| `aggregation` | `none` (default), `hourly`, `daily`, or `monthly`. |
| `fields` | Fields to retrieve: `temperature`, `pressure`, `wind_speed`. Can be specified multiple times. All fields are returned by default. |

### Example request

Retrieve hourly temperature values for the Juan Carlos I station for October 26, 2025 — the day daylight saving time ends:

```http
GET /api/v1/weather?station=89064&start=2025-10-26T00:00:00&end=2025-10-27T00:00:00&aggregation=hourly&fields=temperature
```

On this day, clocks move back from 03:00 to 02:00. Therefore, the `02:00` interval occurs twice: first in daylight saving time (`+02:00`), then in standard time (`+01:00`).

Response (5 of 25 records shown):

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
- For aggregated data, the API returns the average of measurements within the corresponding interval and requested period, rounded to two decimal places.
- Missing values are excluded from average calculations.
- If records exist in an interval but all values for a particular field are missing, the API returns `null` for that field.
- If no records exist for an interval, that interval is not included in the response.
- Invalid parameters, an unknown or duplicate station, or an `end` earlier than `start` result in a `422` response.
- While the initial download for a station has not yet reached the requested `end`, the API returns `503`. After the initial download is complete, `503` is no longer returned: if there is no data for the requested period, the response is empty.

`GET /api/v1/status` shows the earliest and latest saved measurements (`loaded_from`, `loaded_until`) for each station, as well as whether the initial download is still in progress (`loading`).

## Web page

The web page in `frontend/` (TypeScript, Vite, Chart.js) allows users to select the period, stations, aggregation, and fields for API requests. While the initial download is in progress, the page displays the progress for each station. Once the download is complete, the `Data loaded` message appears.

To run without Docker, with the API available locally on port 8000: `cd frontend && npm install && npm run dev`.

## How it works

### Architecture

- The worker retrieves data from AEMET and stores it in PostgreSQL.
- The API reads data only from PostgreSQL. User requests do not access AEMET, so API availability does not depend on the external service, and user requests do not consume its request quota.
- Migrations are applied by Alembic in a separate `migrate` container (`alembic upgrade head`). The API and worker start only after it has finished successfully.
- The web page runs in a separate `frontend` container with nginx, which serves the built page and forwards `/api` requests to the API.

Stations are stored in the `stations` table, and measurements from both stations are stored in the `weather_observations` table. Timestamps are stored in UTC. The completion time of the initial download for each station is recorded in `stations.loaded_at`. While this field is empty, the station is considered to be loading.

### Synchronization

During the initial download, the worker starts from `SYNC_START_DATE`. During subsequent synchronizations, it resumes from the latest saved measurement. Data is downloaded in 30-day windows (AEMET returns no more than 31 days per request). Each window is saved to PostgreSQL immediately.

Downloading continues as long as AEMET returns data. Empty windows before the station began operating are skipped. An empty response for the next window ends the current run.

Synchronization runs once an hour. This interval was chosen based on the assignment, which states that AEMET updates data several times a day. In practice, however, this historical archive endpoint is updated once a year (see the "AEMET data" section for details).

The interval can be configured through `SYNC_INTERVAL_MINUTES`, which defaults to `60` minutes. Since the archive is updated once a year, the interval can be increased to `1440` minutes if there is no need to check for new data every hour.

### Error handling

Each window requires two requests to AEMET: first, AEMET returns a link to the data file, then the worker downloads the file. Requests are made sequentially, with a 2-second delay between them, to stay within AEMET's limit of 40 requests per minute.

- If the request limit is exceeded, the worker waits for 60 seconds.
- For timeouts and `5xx` errors, three retry attempts are made with delays of 1, 2, and 4 seconds.
- If a request still fails after retries, the next synchronization is scheduled in 10 minutes instead of the regular interval.

Main log messages:

| Message | Cause and action |
|---|---|
| `AEMET key invalid or expired` | The key is invalid or has expired (an AEMET API key is valid for 3 months). Obtain a new key and update `AEMET_API_KEY` in `.env`. |
| `rate limited` / `HTTP 5xx` | The request limit has been exceeded or AEMET is temporarily unavailable. The worker retries the request automatically. |
| `unexpected data response` | An error was returned instead of data, for example because the download link expired. The worker will retry the request during the next synchronization. |
| `Skipping 89064: estado=400` | AEMET rejected the request. Check the station ID in `STATIONS`. |

## AEMET data

An examination of data from both stations for the period from January 2023 to March 2026 showed:

- **Update frequency.** According to AEMET documentation, the archive is updated once a year (`Frecuencia de actualización: Anual`). As of December 2026, the latest available data is dated March 13, 2026, so requests for later periods return an empty `data` array.
- **Periods without measurements.** Some periods contain records in which all measurement values are missing (`NaN` in the original AEMET data, stored as `NULL` in the database). For example, this occurs at station 89070 from June to August 2024.
- **Missing records.** A gap of 6 hours and 50 minutes was found in the records for station 89070 in December 2025. This was the only such gap found during the period examined.

**More recent data.** AEMET provides operational hourly SYNOP reports for the last 24 hours through the `/api/observacion/convencional/mensajes/tipomensaje/synop` endpoint. The reports include both Antarctic stations: `BAE JUAN CARLOS I` (89064) and `BAE GABRIEL CASTILLA` (89070).

The current version of the service does not use SYNOP reports: they contain hourly data rather than the original 10-minute measurements. The endpoint also keeps only the last 24 hours, so historical data cannot be reconstructed from it. It returns a single `.tar.gz` archive in BUFR format containing reports from all Spanish stations. The service uses the historical `/api/antartida/...` endpoint specified in the assignment.

## Time zones

The API uses `Europe/Madrid`, regardless of the server's or user's time zone. Daylight saving time transitions are handled using the IANA time zone database.

Timestamps are stored in UTC, while aggregation interval boundaries are calculated using Madrid local time. Therefore, the day when clocks move back contains 25 hours (`02:00+02:00` and `02:00+01:00`), while the day when clocks move forward contains 23 hours.

For input parameters:

- Timestamps with an explicit UTC offset are interpreted using the specified offset, regardless of Madrid local time.
- Timestamps without an offset are interpreted as Madrid local time.
- If local time is ambiguous or does not exist due to a clock transition, the offset in effect before the transition is used.

## Configuration

`.env.example` contains the required AEMET key, the initial download start date, and the PostgreSQL settings. Other parameters can be added to `.env` if the default values need to be changed.

| Variable | Default | Description |
|---|---|---|
| `AEMET_API_KEY` | — | AEMET API key. Required. |
| `DATABASE_URL` | — | PostgreSQL connection URL. Built in `docker-compose.yml` from the `POSTGRES_*` variables. |
| `STATIONS` | `["89064", "89070"]` | Station IDs in JSON format. |
| `SYNC_START_DATE` | `2025-01-01` | Date from which the initial download starts. Applies only to an empty database: if data already exists, the worker resumes from the latest measurement. To load earlier data into an already populated database, it must be recreated: `docker compose down -v`. |
| `SYNC_INTERVAL_MINUTES` | `60` | Interval between synchronization runs, in minutes. |
| `SYNC_RETRY_MINUTES` | `10` | Retry interval after an AEMET error, in minutes. |
| `LOG_LEVEL` | `INFO` | Logging level. |

## Future improvements

- **Preliminary SYNOP data.** The worker could download operational reports from Antarctic stations once an hour and store them in a separate table. After the historical archive is published, these reports could be compared with the 10-minute measurements, keeping both sources separate. This would make recent hourly data available with an approximately one-hour delay.

- **Precomputed aggregates.** Currently, average values are calculated from the original 10-minute measurements for every request. For example, a `monthly` request covering 37 years (the Juan Carlos I history since 1989) reads approximately 2 million rows. If precomputed averages were stored in separate tables, the same request would need to read only 444 rows. Since published historical AEMET data does not change, the worker could recalculate only the intervals affected by new measurements.

- **Pagination.** With `aggregation=none`, requests covering long periods return a large amount of data: approximately 52,000 records per station per year. Pagination would allow retrieving the data in smaller batches.

- **Integration tests.** Current tests use in-memory storage instead of PostgreSQL. Tests against a real database would make it possible to verify SQL queries and data persistence in conditions closer to production.

- **Separate worker scheduling.** The worker currently runs as a continuously running process and manages synchronization intervals itself. An alternative would be to schedule it using cron or Kubernetes CronJob.

- **Metrics and monitoring.** It would be useful to track database lag relative to AEMET, the number of download errors, and API response times. This would help detect synchronization and performance issues more quickly.

- **Handling gaps longer than 30 days.** No such gaps were found in the examined data; the longest detected gap was 6 hours and 50 minutes. However, gaps longer than 30 days are theoretically possible and could cause synchronization to stop. This case should be handled separately.