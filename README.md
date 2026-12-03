# LT Grid Pulse

A data pipeline for the Lithuanian power grid: it ingests day-ahead electricity prices, grid load and generation, and weather data, models them with dbt into a star schema, and serves them on a dashboard.

**Status: v0.1 + weather.** The Elering price ingest and the meteo.lt weather ingest (observations and
forecasts) run from the command line and write Parquet. More sources, orchestration and modelling come in
later versions.


## Data sources

| Source | Data | Status |
|---|---|---|
| [Elering API](https://dashboard.elering.ee/assets/api-doc.html) | LT day-ahead prices, 15-minute intervals | ✅ v0.1 |
| [api.meteo.lt](https://api.meteo.lt/) | hourly weather observations (5 stations), long-term forecasts (5 cities) | ✅ |

## Setup

Requires [uv](https://docs.astral.sh/uv/) (it installs Python 3.12 for you if needed).

```bash
git clone https://github.com/ArturasSosnovskis/lt-grid-pulse.git
cd lt-grid-pulse
uv sync          # creates .venv and installs all dependencies
```

## Usage

### Elering prices

Fetch Elering LT prices for a date range and write them to a Parquet file:

```bash
uv run lt-grid-pulse elering --start 2026-10-01 --end 2026-10-31 --out data/raw/elering_2026-10.parquet
```

| Option | Meaning |
|---|---|
| `--start` | first day to fetch, `YYYY-MM-DD`, Vilnius local calendar day |
| `--end` | last day to fetch, **included** |
| `--out` | Parquet file to write; missing folders are created, an existing file is replaced |

Run `uv run lt-grid-pulse elering --help` for the full option list.


### Output

One row per 15-minute interval:

| Column | Type | Meaning |
|---|---|---|
| `ts_utc` | timestamp, UTC | start of the interval |
| `price` | float | day-ahead price, EUR/MWh |

Rows per local day: 96 normally, 92 on the spring clock change, 100 on the autumn one.
October 2026 gives 2,980 rows.

Every raw row is checked before it's kept: the price must be a number between -500 and 4,000 EUR/MWh,
the timestamp a whole number of seconds. Rows that fail never reach the output file; they go to a
**quarantine file** next to it, `<out name>_quarantine.parquet` (e.g. `elering_2026-10_quarantine.parquet`):

| Column | Type | Meaning |
|---|---|---|
| `day` | date | the requested local day the row came with |
| `raw` | text | the original row as JSON, unchanged |
| `reason` | text | why it failed, e.g. `price: Input should be a valid number` |

The quarantine file is written only when at least one row failed; a clean run removes an old one.
A bad row doesn't stop the run: good + quarantined rows must still add up to the day's full count.

### Behaviour on errors

- Start date after end date: the command stops before any API call, exit code 2.
- A day that is incomplete or not yet published: the run fails and **no file is written**
  (all or nothing). Elering publishes the next day's prices around midday CET.
- Temporary API or network errors are retried with a back-off before giving up.

### Weather observations (meteo.lt)

Fetch hourly observations from 5 stations (`vilniaus-ams`, `kauno-ams`, `klaipedos-ams`, `siauliu-ams`,
`panevezio-ams`) for a range of Vilnius local days:

```bash
uv run lt-grid-pulse meteo-observations --start 2026-10-01 --end 2026-10-31 --out data/raw/meteo_2026-10.parquet
```

Options are the same as for `elering` (`--start`, `--end` included, `--out`). The run first checks that all
5 stations still exist and stops with an error if one is missing.

- The API returns UTC dates, so a local day needs two of them (17 Nov local = 16 Nov 22:00 to 17 Nov 22:00
  UTC). Each UTC date is fetched once per station: N + 1 requests per station for N days.
- Requests are paced to stay under meteo.lt's limit of 180 per minute. October 2026: 3,725 rows
  (5 stations × 745 hours), about 160 requests.
- Rows per station per local day: 24 normally, 23 on the spring clock change, 25 on the autumn one.
  A missing hour prints a warning (station, day, expected vs got) and does not stop the run.

Output, one row per station per hour:

| Column | Type | Meaning |
|---|---|---|
| `station_code` | text | meteo.lt station code |
| `ts_utc` | timestamp, UTC | observation time |
| `airTemperature`, `feelsLikeTemperature`, `windSpeed`, `windGust`, `windDirection`, `cloudCover`, `seaLevelPressure`, `relativeHumidity`, `precipitation`, `snowDepth`, `conditionCode` | as in the API | measurements, source names kept (renamed in dbt staging later) |

A `null` measurement is a missing reading (e.g. a sensor down) and is kept as missing. A row is quarantined
only when its timestamp is missing or unreadable, or a value has the wrong type or is out of bounds
(temperature -60…60 °C, wind 0…75 m/s, direction 0…360, cloud cover and humidity 0…100 %, pressure
900…1,100 hPa, precipitation and snow depth ≥ 0). The quarantine file works as for Elering; the `reason`
starts with the station code.

### Weather forecast (meteo.lt)

Fetch the latest long-term forecast (~85 future hours, up to ~7 days) for `vilnius`, `kaunas`, `klaipeda`,
`siauliai` and `panevezys`:

```bash
uv run lt-grid-pulse meteo-forecast --out data/raw/meteo_forecast.parquet
```

A forecast is a **snapshot**: meteo.lt publishes a new one every few hours. The forecast creation time
(UTC) is added to the file name, e.g. `data/raw/meteo_forecast_20261202T171734Z.parquet`, so:

- rerunning while the same forecast is current overwrites that file with identical rows;
- a newer forecast gets a new file, and older ones are kept.

Output: `place_code`, `forecast_created_utc`, `ts_utc` (forecast hour, UTC), then the forecast fields with
their source names (`airTemperature`, …, `totalPrecipitation`, `conditionCode`). Bad rows go to
`<file name>_quarantine.parquet` next to it. If no valid rows come back at all, nothing is written and the
command exits with code 1.

## Development

```bash
uv run pytest      # run the tests
```

Project layout:

```
src/lt_grid_pulse/
├── cli.py           # command-line entry point (typer)
├── ingest/
│   ├── elering.py   # Elering client: fetch, filter, completeness check
│   ├── meteo.py     # meteo.lt client: stations, observations, forecasts
│   └── models.py    # pydantic row models + quarantine row, sanity bounds
└── utils/
    ├── api_call_retry.py  # shared HTTP GET with retries and back-off
    └── timez.py     # UTC / Europe/Vilnius helpers, DST-aware day bounds
tests/               # pytest tests
docs/                # learning log and daily notes
```

Secrets (such as the ENTSO-E token) go in `.env`, which is git-ignored. Downloaded data goes in `data/`,
also git-ignored.