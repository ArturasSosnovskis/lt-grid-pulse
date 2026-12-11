# LT Grid Pulse

A data pipeline for the Lithuanian power grid: it ingests day-ahead electricity prices, grid load and generation, and weather data, models them with dbt into a star schema, and serves them on a dashboard.

**Status: v0.1 + weather + ENTSO-E grid data.** The Elering price ingest, the meteo.lt weather ingest (observations and
forecasts) and ENTSO-E actual electricity load, generation and cross-border flows run from the command line and write Parquet.


## Data sources

| Source | Data | Status |
|---|---|---|
| [Elering API](https://dashboard.elering.ee/assets/api-doc.html) | LT day-ahead prices, 15-minute intervals | ✅ v0.1 |
| [api.meteo.lt](https://api.meteo.lt/) | hourly weather observations (5 stations), long-term forecasts (5 cities) | ✅ |
| [ENTSO-E Transparency Platform](https://transparency.entsoe.eu/) | LT actual electricity total load, generation per production type, cross-border flows; in 15-minute intervals (token required) | ✅ |

## Setup

Requires [uv](https://docs.astral.sh/uv/) (it installs Python 3.12 for you if needed).

```bash
git clone https://github.com/ArturasSosnovskis/lt-grid-pulse.git
cd lt-grid-pulse
uv sync          # creates .venv and installs all dependencies
```

For ENTSO-E data you also need a free API token:
[request one](https://transparencyplatform.zendesk.com/hc/en-us/articles/12845911031188-How-to-get-security-token),
then put it in `.env` in the project root (git-ignored, never commit it):

```bash
ENTSOE_API_TOKEN=your-token-here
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

### Grid load (ENTSO-E)

Fetch Lithuania's total load for a range of local days.
```bash
uv run --env-file .env lt-grid-pulse entsoe-load --start 2026-10-01 --end 2026-10-31 --out data/raw/entsoe_load_2026-10.parquet
```
Same options as `elering` (`--start`, `--end` included, `--out`).
One request per day; each takes about 7 seconds, so a month takes about 3.5 minutes.

Output, one row per 15-minute interval:

| Column | Type | Meaning |
|---|---|---|
| `ts_utc` | timestamp, UTC | start of the interval |
| `load_mw` | float | average load in the interval, MW |

Rows per local day: 96, 92 on the spring clock change, 100 on the autumn one. October 2026 gives 2,980 rows.

- ENTSO-E leaves a data point out when its value equals the previous one; the parser fills it with the previous value.

### Generation per production type (ENTSO-E)

Fetch Lithuania's electricity generation per production type for a range of local days:
```bash
uv run --env-file .env lt-grid-pulse entsoe-generation --start 2026-10-01 --end 2026-10-31 --out data/raw/entsoe_generation_2026-10.parquet
```
Same options as `entsoe-load`. One request per day, a month takes about 5-10 minutes.

Output, one row per production type per 15-minute interval (long format):

| Column | Type | Meaning |
|---|---|---|
| `ts_utc` | timestamp, UTC | start of the interval |
| `psr_type` | text | ENTSO-E production type code, e.g. `B19` = wind onshore, `B16` = solar ([code list](https://transparencyplatform.zendesk.com/hc/en-us/articles/15856995130004-Production-Type-and-Fuel-Type)) |
| `is_consumption` | bool | `True` = power the unit **took** from the grid (pumped storage, batteries) |
| `quantity_mw` | float | average generation (or consumption) in the interval, MW |

- Pumped storage (`B10`) and energy storage (`B25`) both produce and consume. ENTSO-E sends the consumption
  as a second series with the same code, so these types have two rows per interval: one with
  `is_consumption = False` and one with `True`. Both values are ≥ 0.
- The key of a row is (`ts_utc`, `psr_type`, `is_consumption`). Codes are kept as is.
- 17 Nov 2026: 11 series (9 codes, 2 with consumption) × 96 = 1,056 rows. October 2026: 32,780 rows.
  A production type that reports nothing on some day is not an error; it's just missing that day.
- Each series that is present must cover the full day (96 / 92 / 100 rows), or the run stops.

### Cross-border physical flows (ENTSO-E)

Fetch physical flows on Lithuania's three borders for a range of local days:
```bash
uv run --env-file .env lt-grid-pulse entsoe-flows --start 2026-10-01 --end 2026-10-31 --out data/raw/entsoe_flows_2026-10.parquet
```
Same options as `entsoe-load`. Each direction is its own request, so one day takes 6 requests; a month
takes about 50 minutes.

Output, one row per direction per 15-minute interval:

| Column | Type | Meaning |
|---|---|---|
| `ts_utc` | timestamp, UTC | start of the interval |
| `from_zone` | text | EIC code of the zone the power leaves |
| `to_zone` | text | EIC code of the zone the power enters |
| `flow_mw` | float | average physical flow in that direction, MW (≥ 0) |

Directions (both ways on each border):

| Border | Zone code |
|---|---|
| Latvia | `10YLV-1001A00074` |
| Poland (LitPol Link) | `10YPL-AREA-----S` |
| Sweden SE4 (NordBalt) | `10Y1001A1001A47J` |

Lithuania is `10YLT-1001A0008Q`. Example: `from_zone = 10YLT-1001A0008Q`, `to_zone = 10YLV-1001A00074` is
export from LT to LV.

- Flows are not netted here: LT→LV and LV→LT are both kept. Net import per border is computed later in dbt.
- All 6 directions must be present with the full day, or the run stops.
- 17 Nov 2026: 6 × 96 = 576 rows. October 2026: 17,880 rows.

### Common to all ENTSO-E commands

- Start date after end date or input not in YYYY-MM-DD format: the commands stop before any API call, exit code 2.
- A day that is incomplete or not yet published stops the run; no file is written.
- Rows outside 0…5,000 MW go to `<out name>_quarantine.parquet`, as for Elering.
- Temporary API or network errors are retried with a back-off before giving up.
- HTTP errors report only the status code and the day; the token is never printed.
- Rows are written in a fixed order, so rerunning the same range gives a byte-identical file.
- 17 Nov 2026 was cross-checked against [entsoe-py](https://github.com/EnergieID/entsoe-py): every generation
  value and the LT→LV flow match exactly.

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
│   ├── entsoe.py    # ENTSO-E client: XML parsing, one-day fetch and validation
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