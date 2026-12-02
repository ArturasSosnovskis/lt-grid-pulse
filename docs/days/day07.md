# Day 7 (planned Tue 24 Nov, started Wed 25 Nov 2026): meteo.lt client

Tracker: "Stations, latest + by-date observations, long-term forecast; respect 180 req/min."
Deliverable: **`ingest/meteo.py`** (+ a `meteo` CLI command).
Schedule: Tuesday and Thursday had no work. Day 7 started Wed 25 Nov (Steps 1-2 done, Step 3 started), continues
Fri 27 Nov and Sat 28 Nov with the full plan. About 3 days behind the tracker (Fri 27 Nov = planned Day 10);
the buffer days (Day 45, Day 55) absorb it.

**Why:** the marts on Day 34 join price and load to **temperature and wind**
(`fct_energy_balance_hourly`), and the Day 44 analysis is "price vs wind". Weather is the third source and the
first one that is **not** in 15-minute intervals and **not** in Vilnius-local days. Three new things vs Elering:

| | Elering (Days 3-6) | meteo.lt (today) |
|---|---|---|
| Grain | 1 price per 15 min, one zone | 1 observation per **hour per station**, 5 stations |
| "A day" in the API | you send any UTC start/end | the by-date endpoint returns a **UTC date** (00:00-23:00 UTC, always 24 rows) |
| Time format | Unix seconds (int) | `"2026-11-24 08:00:00"`: a string, **no offset** (UTC by the field name) |
| Missing values | a null price is a broken row | nulls are **normal** (sensor down): kept, not quarantined |
| Limits | none | **180 requests/minute** (the `X-RateLimit-Limit: 180` response header) |

```
                                 ┌──────────────────────── TODAY ────────────────────────┐
api.meteo.lt ──► stations list ──► by-date observations (2 UTC dates per local day, 5 stations)
                                 ──► validate each row (pydantic) ──► good ──► local-day filter ──► data/raw/meteo_*.parquet
                                                                └──► bad ──► data/raw/meteo_*_quarantine.parquet
             ──► latest observations (last 24 h, for the hourly DAG on Day 24)
             ──► long-term forecast per city (a snapshot, Saturday)
```

SQL equivalent: three extracts from one source into one raw table per dataset, with a rejects table.
```sql
-- like an ODI load plan step looping over a list of stations, one extract per station per date
INSERT INTO raw.meteo_observation (station_code, ts_utc, air_temperature, wind_speed, ...)
SELECT :station_code, CAST(observationTimeUtc AS TIMESTAMP) AT TIME ZONE 'UTC', ...
FROM   ext.meteo_by_date(:station_code, :utc_date)
WHERE  ts_utc >= :local_day_start_utc AND ts_utc < :local_day_end_utc;
```

## Input -> output

Values below are real (checked 25 Nov 2026), station `vilniaus-ams`.

| | What | Expected |
|---|---|---|
| In | `GET /v1/stations` | 52 stations; the 5 we use: `vilniaus-ams`, `kauno-ams`, `klaipedos-ams`, `siauliu-ams`, `panevezio-ams` |
| In | `GET /v1/stations/vilniaus-ams/observations/2026-11-17` | 24 rows, `2026-11-17 00:00:00` … `2026-11-17 23:00:00` (UTC) |
| In | same for `.../2026-10-25` (clock change day) | still **24** rows: UTC has no clock change |
| In | `.../nope-ams/...` or date `2026-13-01` | HTTP **404**, body `{"error":{"code":404,"message":"Not Found"}}` |
| Out | local day **17 Nov** for Vilnius | **24** rows, `2026-11-16 22:00 UTC` … `2026-11-17 21:00 UTC`; first row `airTemperature` 3.6, `windSpeed` 4.7 |
| Out | local day **25 Oct** (autumn) | **25** rows, `2026-10-24 21:00` … `2026-10-25 21:00` UTC; first row 7.9 °C |
| Out | local day **29 Mar 2026** (spring) | **23** rows, `2026-03-28 22:00` … `2026-03-29 20:00` UTC; first row 6.2 °C |
| Out 1 | `meteo-observations --start 2026-10-01 --end 2026-10-31 --out data/raw/meteo_2026-10.parquet` | **3,725 rows** (5 stations × 745 hours: 31 × 24 + 1 for the autumn clock change); 0 quarantined; **160 requests**, no 429 |
| Out 2 | Out 1 again | same rows, same counts (idempotent); no quarantine file |
| Tests | fake UTC dates with a `"windSpeed": null` row | row **kept**, `windSpeed` missing in the output |
| Tests | a row with `"airTemperature": "7.9"` (text) or `120` | quarantined, reason names `airTemperature` |
| Tests | a fake local day with 1 hour missing | **no** crash; a warning with the station, day and "23 of 24 hours" |

(October has nulls: e.g. 41 empty values across 24 Vilnius rows on 9 Oct, mostly `cloudCover`, wind and
`feelsLikeTemperature`. They must all arrive in the file as missing, not drop rows and not quarantine.)

**Decisions made:**
- **A day = a Vilnius local day**, same as Elering, so all raw files line up. A local day overlaps **two** UTC dates
  (17 Nov local = 16 Nov 22:00 UTC → 17 Nov 22:00 UTC), so it needs both by-date files. For a range, fetch every
  UTC date from **the day before `start`** to `end` **once** per station (N + 1 requests, not 2N), then cut.
- **Stations:** the 5 AMS stations above, as one named constant. Check them against the stations list at the start
  of a run and fail loudly if one is gone (a renamed station would otherwise just 404 on every date).
- **Output columns:** `station_code`, `ts_utc` (aware UTC datetime), then the measurement fields **with their
  source names** (`airTemperature`, `windSpeed`, …). Renaming to snake_case is dbt staging's job (Day 32).
- **Nulls are allowed** in every measurement field; only the timestamp is required. A null is a missing reading,
  not a broken row.
- **Strict model + sanity bounds** as named constants with a comment (like Day 6): temperature -50…50 °C,
  wind speed/gust 0…75 m/s, wind direction 0…360, cloud cover and humidity 0…100 %, precipitation and snow depth ≥ 0,
  pressure 900…1,100 hPa. An `int` where a float is expected is fine (strict mode allows it: `7` → `7.0`).
- **Missing hours = warning, not an error.** Unlike a price day, one station's sensor outage must not stop the
  other four. The count check reports it; failing on gaps comes with dbt tests (Day 38: "no gaps").
- **Rate limit: stay at or under 3 requests per second** (180/min) with a fixed pause between requests, and keep
  429 retryable (it already is in the Elering retry loop).
- **One retry loop for the whole project:** move the Elering retry loop into a shared helper both clients use.
  The October Elering file must stay identical.
- **Quarantine like Day 6:** a file only when there are bad rows; a clean run removes an old one.
- **Forecast (Saturday):** a snapshot. Each run stores `forecastCreationTimeUtc` as a column so two runs on
  different forecasts can be told apart. Not "identical on rerun" by nature: same creation time → same rows.

## Done when

- [x] Work on branch `feat/meteo-client`
- [x] Explored the API with `curl` and can say why a local day needs two UTC dates
- [x] Shared retry helper used by Elering; tests green; October Elering file identical to the v0.1 copy
- [ ] Station list fetched; the 5 codes checked against it
- [ ] A pydantic model for one observation row; nulls kept, bad types/bounds rejected (tests)
- [ ] Observations for one station and one local day: 24 / 25 / 23 rows on the three days above (tests on fake data)
- [ ] Latest-observations function returns the last 24 hours as aware UTC rows
- [ ] CLI `meteo-observations --start --end --out`: Out 1 and Out 2 as expected, 160 requests, paced
- [ ] Long-term forecast for the 5 cities saved with its creation time
- [ ] `uv run pytest` green; README updated; PR opened, reviewed, merged; branch deleted
- [ ] Week 1 practice: still open (see the end of this file)
- [ ] 2 lines in `docs/learning-log.md`

## Plan (about 5 hours, two sessions)

| Step | What | Kind | Time | When |
|---|---|---|---|---|
| 1 | Branch; explore the API with `curl` | setup | 25 min | Wed |
| 2 | Move the retry loop into a shared helper; Elering regression | coding | 40 min | Wed |
| 3 | Stations: fetch, check the 5 codes | coding | 20 min | Wed |
| 4 | Observation model + tests | coding | 50 min | Wed |
| 5 | Observations for a local day (two UTC dates → cut → validate → count) + tests | coding | 1 h | Wed |
| 6 | Latest observations | coding | 15 min | Wed (or Sat) |
| 7 | CLI `meteo-observations` with pacing; Out 1-2 | coding | 45 min | Sat |
| 8 | Long-term forecast snapshot | coding | 40 min | Sat |
| 9 | README, PR, review, merge | setup | 20 min | Sat |
| 10 | Close the day | close | 10 min | Sat |

Weak points that fit the whole day: a value computed but not kept (Days 1, 3, 4, 5, 6): today every fetch
returns rows that must be collected, not printed; a parameter ignored for a hard-coded value (Days 3, 5): the
station code and the date must come from the parameters; type at the edges (Days 3, 4, 5, 6): the API's time is a
**string without an offset**, the pipeline needs an **aware UTC datetime**; edge cases first (Days 2, 3, 5, 6):
the two clock-change days are your first tests; callers not updated after a signature change (Day 6): Step 2.

## Step 1: branch and explore the API (setup: full how)

### Know first: reading an API with curl
`curl` is the command-line HTTP client (comes with Ubuntu/WSL, nothing to install). It's the quickest way to see
what an endpoint really returns before writing code: like running a `SELECT TOP 10` before writing the ETL.
- `-s` silent (no progress bar), `-i` print the response headers too, `-o file` save the body.
- `| python3 -m json.tool` pretty-prints JSON (stdlib, nothing to install). Day 11 brings `jq` for this.
- Response headers carry metadata: `X-RateLimit-Limit` (your allowance per minute) and `X-RateLimit-Remaining`
  (what's left this minute). Think of them as `@@ROWCOUNT`-style info next to the result.

[api.meteo.lt documentation](https://api.meteo.lt/) (one page, in Lithuanian: the field lists explain each value and when it's `null`, e.g. `cloudCover` is null when fog hides the sky; **"Užklausų ribojimas"** = request limits),
[curl man page](https://curl.se/docs/manpage.html)

### Do
```bash
git switch main && git pull
git switch -c feat/meteo-client

curl -s https://api.meteo.lt/v1/stations | python3 -m json.tool | head -20
curl -s https://api.meteo.lt/v1/stations | python3 -m json.tool | grep '"code"' | grep -E 'vilniaus|kauno|klaipedos|siauliu|panevezio'

curl -si https://api.meteo.lt/v1/stations/vilniaus-ams/observations/2026-11-17 | head -12   # headers
curl -s  https://api.meteo.lt/v1/stations/vilniaus-ams/observations/2026-11-17 | python3 -m json.tool | head -25
curl -s  https://api.meteo.lt/v1/stations/vilniaus-ams/observations/2026-10-25 | python3 -m json.tool | grep -c observationTimeUtc
curl -si https://api.meteo.lt/v1/stations/nope-ams/observations/latest | head -1
```
Check yourself (write the answers down, you'll need them in Steps 4-5):
1. What are the first and last `observationTimeUtc` values on 17 Nov? In which time zone?
2. How many rows does 25 Oct have? Why not 25?
3. The Vilnius local day 17 Nov starts at what UTC time? Which two by-date files does it need?
4. What do `X-RateLimit-Limit` and `X-RateLimit-Remaining` say?
5. Which fields are numbers, which a string, and which can be `null` (try `2026-10-09`)?
6. What status does a wrong station code give? Will the current retry loop retry it or raise straight away?

Nothing to commit yet.

## Step 2: one shared retry helper (coding: what only)

### Know first: moving code without changing behaviour (refactoring)
Today's client needs the same retry loop as Elering: network errors and timeouts retried, 429 and 5xx retried,
other 4xx raised at once, back-off between attempts. Copy-pasting it means two loops that slowly drift apart. Move it
into one place both clients import. SQL comparison: turning the same `TRY…CATCH` + retry block, pasted into
two stored procedures, into one shared procedure both `EXEC`.

The rule for a refactor: **behaviour stays identical**, and you prove it. Here the proof is the Day 6 regression:
the October Elering file regenerated after the move must equal `data/raw/elering_2026-10_v01.parquet`.

- A helper that takes a URL and the query parameters and gives back the **response** (not the JSON: the
  caller decides what to do with the body, and the Elering caller checks `success`).
- **Needs:** nothing new. The helper's module imports what the loop already uses (`httpx`, `time`);
  `elering.py` imports the helper with the full path from `src/` (`from lt_grid_pulse.utils.<module> import …`,
  Day 5's lesson on where imports start).
- Trap (Day 6 repeat): after the move, look for every caller and every `import` that changed. `elering.py`
  may no longer need `time`; anything left unused gets a grey underline in VS Code.

[Refactoring Guru: Extract Method](https://refactoring.guru/extract-method)

### Do
1. Create a module under `utils/` for HTTP helpers and move the loop there as one function. Same attempts, back-off,
   timeout and messages as today.
2. `fetch_elering_api_nps_controller` calls it; the `success` check stays in Elering.
3. `uv run pytest` green. Regenerate October (the Day 6 command) and compare with the v0.1 copy: same result as
   on Day 6 (identical). Check the file's timestamp first (Day 6 lesson: don't compare against a file that
   wasn't regenerated).
4. Commit (`git add <files>`, `git status`, no `-a`; then `git log --oneline -1`).

Wrong looks like: the helper returns `r.json()` (Elering can't check the status anymore, meteo can't reuse it as
is); the helper has `BASE_URL` inside it (a hard-coded source); `elering.py` still has its own copy of the loop.

## Step 3: stations (coding: what only)

### Know first: a "reference list" call
`/v1/stations` is a small dimension table: code, name, coordinates. We don't store it today (it becomes
`dim_station` on Day 18, SCD2 on Day 37); we use it to **check our constant** before a run. SQL comparison:
`IF EXISTS (SELECT 1 FROM ref.station WHERE code = @code)` before a load, instead of letting the load find out.

### Do
1. A module `ingest/meteo.py` with the base URL and a named constant holding the 5 station codes.
2. A function that returns the station list (rows as dicts) through the Step 2 helper.
3. A function that raises a `ValueError` naming the missing code(s) if any of our 5 isn't in that list; returns
   nothing when all are there.

| Our codes | Stations list contains | Expected |
|---|---|---|
| the 5 AMS codes | all 5 | no error |
| 5 codes + `"nope-ams"` | the real 52 | `ValueError` mentioning `nope-ams` (and only it) |

Test the second row with a fake list in pytest (no network in tests). Commit.

## Step 4: the observation model (coding: what only)

### Know first: optional fields and timestamps without an offset
**Needs:** `from pydantic import BaseModel, ConfigDict, Field` (as on Day 6). For the timestamp check, see the
validator link below: still `from pydantic import …`.

1. **Optional (nullable) fields.** On Day 6 every field was required and `None` was an error. Here `None` is a
   valid value. In a hint, "a float or None" is written the way you wrote it on Day 6 for the aggregates; in
   pydantic that alone makes `None` accepted. SQL comparison: `wind_speed DECIMAL(5,1) NULL` vs `NOT NULL`.
   Bounds (`ge`/`le`) apply only when there **is** a value.
2. **Timestamps without an offset.** `"2026-11-24 08:00:00"` is a *naive* time: no zone in it. The field name says
   UTC, so **you** attach UTC. Your Day 2 `parse_iso` refuses naive strings on purpose, so don't use it as is.
   Two options; pick one and say why in a comment:
   - keep the field a string in the model and convert in the parse step, or
   - let the model check and convert it (pydantic's validator, see the link).
   SQL comparison: `CONVERT(datetime2, '2026-11-24 08:00:00')` gives a time with no zone; you still need
   `AT TIME ZONE 'UTC'` to get a `datetimeoffset`.
3. **Field names with capitals.** The model's field names match the source keys exactly (`airTemperature`),
   so no aliases are needed. (Aliases come up on Day 32's renames.)

```python
# not today's model: what an optional field looks like
class Reading(BaseModel):
    sensor: str
    value: float | None = None


Reading(sensor="a", value=None)  # fine: value is None
Reading(sensor="a")  # also fine: the default is used
```
[Pydantic: required vs optional fields](https://docs.pydantic.dev/latest/concepts/models/#required-fields),
[Pydantic: field validators ("after" validators)](https://docs.pydantic.dev/latest/concepts/validators/#field-validators),
[Python: aware and naive objects](https://docs.python.org/3.12/library/datetime.html#aware-and-naive-objects)

### Do
1. Model for one raw observation in `ingest/models.py`: strict, the timestamp required, all 11 measurement fields
   nullable, bounds from the decisions as named constants with a comment.
2. Tests (parametrize, one case per row; separate tests for "valid" and "invalid", Day 6 lesson):

| Row | Expected |
|---|---|
| the real 17 Nov 00:00 Vilnius row (copy it from Step 1) | valid |
| same, `windSpeed: null` | valid, `windSpeed` is None |
| same, `airTemperature: 7` (int) | valid, `7.0` |
| same, `airTemperature: "7.9"` | invalid, error on `airTemperature` |
| same, `airTemperature: 50` / `50.1` | valid / invalid (the boundary pair, Day 6 lesson) |
| same, `cloudCover: -1` | invalid |
| same, `observationTimeUtc` missing | invalid |
| same, `observationTimeUtc: "yesterday"` | invalid (if the model checks the time) or fails in Step 5 (if not): decide, test it in the right place |

Commit.

## Step 5: observations for one local day (coding: what only)

### Know first: cutting a local day out of UTC dates
A local day is a window `[start_utc, end_utc)` (Day 2's `local_day_bounds_utc`). The API hands you UTC days.
So: take the rows of **both** UTC dates the window touches, keep the ones inside the window, validate them,
count them. Expected count = hours in the local day: 24, or 23/25 on clock-change days. A Day 2 helper already
counts intervals in a local day; check what its other parameter is for.
SQL comparison: `WHERE ts_utc >= @start AND ts_utc < @end` over a `UNION ALL` of two daily partitions.

Same shape as Day 6's parse step: in-window rows → validate → good or quarantine; out-of-window rows → dropped.
Differences: every row gets the `station_code`; a shortfall is a **warning** (print), not an error.

[Python: datetime.replace / tzinfo](https://docs.python.org/3.12/library/datetime.html#datetime.datetime.replace)

### Do
1. A function that fetches one station's observations for one **UTC date** (raw rows). It must 404-raise on a
   wrong code or date (does the Step 2 helper already do that? Step 1 question 6).
2. A function that takes a station code, a **local** day and the raw rows (from the two UTC dates) and returns
   `(good_rows, quarantined_rows)`; good rows have `station_code`, `ts_utc` (aware UTC) and the 11 measurements.
3. Tests on **fake** rows (build them in the test: hourly UTC timestamps), no network:

| Local day | Fake input | Expected |
|---|---|---|
| 17 Nov 2026 | hourly rows 16 Nov 00:00 → 17 Nov 23:00 UTC (48 rows) | 24 good; first `2026-11-16 22:00+00:00`, last `2026-11-17 21:00+00:00` |
| 25 Oct 2026 | 24 Oct 00:00 → 25 Oct 23:00 UTC | 25 good |
| 29 Mar 2026 | 28 Mar 00:00 → 29 Mar 23:00 UTC | 23 good |
| 17 Nov 2026 | as row 1, one in-window row removed | 23 good, warning printed, **no** error |
| 17 Nov 2026 | as row 1, one in-window `airTemperature: "x"` | 23 good, 1 quarantined, no warning (23 + 1 = 24) |

4. A quick real check (one-liner in the terminal with `uv run python -c "…"`, not a `__main__` scratch block):
   Vilnius, 17 Nov → 24 rows, first `airTemperature` 3.6. Commit.

Wrong looks like: 48 rows (no cut); 24 rows on 25 Oct (cut by UTC date, not by the local window); `ts_utc` printed
without `+00:00` (naive); a row with a null wind missing from the output.

## Step 6: latest observations (coding: what only)

### Know first: "latest" is a rolling window, not a day
`/observations/latest` returns the **last 24 hours** up to the last full hour: e.g. at 10:08 Vilnius on 25 Nov it
gave `2026-11-24 08:00` … `2026-11-25 07:00` UTC. It's what the hourly DAG (Day 24) and the stream producer
(Day 47) will poll. There's no "local day" to check it against, so no count check: only validation.
SQL comparison: `WHERE ts_utc > DATEADD(hour, -24, @last_full_hour)` vs a `WHERE` on a date.

### Do
A function for one station that returns `(good_rows, quarantined_rows)` for the latest window, reusing the Step 5
validation (don't copy it: if the Step 5 function is shaped so it can't be reused, split out the part that can).
Expected: 24 rows (or fewer, never more), all aware UTC, the last one within ~2 hours of now. Commit.

## Step 7: CLI with pacing (coding: what only) (Saturday)

### Know first: rate limits
180 requests per minute per IP address. Going over gives **429 Too Many Requests**; your retry loop would back off and
try again, but the polite way is to not hit it. Simplest: a fixed pause between requests so you can't exceed
3 per second. October for 5 stations = 5 × 32 UTC dates = **160** requests ≈ 1 minute. Two months would be 305:
that's when pacing matters (Day 10 backfills 2 years).
SQL comparison: Snowflake's warehouse concurrency limit: extra queries wait in a queue instead of failing.
**Needs:** `time` (stdlib, `import time`), already used in the retry loop.

[api.meteo.lt: "Užklausų ribojimas" (request limits)](https://api.meteo.lt/): 180 per minute **and** no more than 20,000 per day per IP, or the IP may be blocked without warning (matters for the Day 10 two-year backfill: 5 stations × ~730 dates ≈ 3,650, fine in one day).

### Do
1. `meteo-observations --start --end --out` in `cli.py`, same options and messages as `elering`. It checks the stations first,
   then per station fetches each UTC date once (the day before `start` … `end`), then cuts each local day.
2. A per-day summary line (station, day, rows, quarantined, warning if short) and a total. Quarantine file rules as Day 6.
3. Run Out 1 and Out 2. Count your requests (a counter, or the summary) = 160; elapsed time ≈ 1 min.

| Check | Expected |
|---|---|
| rows in the file | 3,725 |
| rows per station | 745 each |
| `ts_utc` min / max | `2026-09-30 21:00+00:00` / `2026-10-31 21:00+00:00` (the window ends at 22:00, excluded) |
| rows per station on 25 Oct local | 25 |
| quarantine file | none |

Wrong looks like: 3,720 (the 25-hour day lost an hour: cut by UTC date); 7,440 (both UTC dates kept, no cut, or
fetched twice); 320 requests (two fetches per local day instead of N + 1).
Commit.

## Step 8: long-term forecast (coding: what only) (Saturday)

### Know first: a snapshot, not a history
`/v1/places/{place}/forecasts/long-term` returns ~85 future timestamps (hourly for ~3 days, then every 3 hours, up
to ~7 days) plus `forecastCreationTimeUtc`. Forecasts use **place** codes (`vilnius`, `kaunas`, `klaipeda`,
`siauliai`, `panevezys`), not station codes. Every few hours there's a new forecast for the same future hours. So
the grain is `(place, creation time, forecast time)`: without the creation time, two runs overwrite each other.
SQL comparison: a daily snapshot fact (`snapshot_date` in the key), like an inventory or open-orders snapshot.

### Do
A function per place returning rows with `place_code`, `forecast_created_utc`, `ts_utc` and the measurement fields
(validate them with a model; note `totalPrecipitation` vs `precipitation` in observations), and a CLI command that
writes all 5 to one file whose name includes the creation time. Run twice within the same hour: same creation time,
same rows. Commit.

## Step 9: README, PR, merge (setup: full how) (Saturday)

```bash
uv run pytest
git status                         # nothing unexpected; no data files
git push -u origin feat/meteo-client
```
README: add the `meteo` (and forecast) commands under the Elering one, with the full `uv run lt-grid-pulse …` form
and what each file contains. Open the PR on GitHub (Day 5/6 way), ask me for a review, fix, merge, then
`git switch main && git pull && git branch -d feat/meteo-client && git fetch --prune`.

## Step 10: close the day

End-of-day summary + weak points from me; then you write the 2 log lines and commit. I update the tracker and the
lineage page.

## Week 1 practice (still open)
`docs/days/week01_practice.md`, working in `drills/week01_tasks.py`: task 1 half done, tasks 2-8 open. Today
matches **task 7 (type at the edges)**: the naive time string is exactly that topic; do it before Step 4 if you
have 20 minutes. Task 8 (git habit) runs on today's commits anyway.
