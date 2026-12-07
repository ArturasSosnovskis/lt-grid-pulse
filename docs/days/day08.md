# Day 8 (planned Wed 25 Nov, started Thu 3 Dec 2026): ENTSO-E actual load (XML)

Tracker: "Own client for actual total load A65/A16, zone 10YLT-1001A0008Q; parse XML with lxml; compare with entsoe-py."
Deliverable: **`ingest/entsoe.py` (load)** (+ an `entsoe-load` CLI command).
Schedule: about 6 days behind (3 Dec = planned Day 14). **Fast version**: same scope, fewer and bigger steps,
everything you already did twice (validation model, quarantine, CLI, PR) gets one line instead of a section.

**Why:** load (how much electricity Lithuania uses, in MW) is the base of `fct_energy_balance_hourly` (Day 34):
load vs generation vs imports vs price. It's the first source that is **XML** and the first that needs a **secret**
(the token). Days 9 (generation, flows) and 10 (backfill) reuse everything you build today.

| | Elering | meteo.lt | ENTSO-E (today) |
|---|---|---|---|
| Format | JSON | JSON | **XML with a namespace** |
| Auth | none | none | **`securityToken`** query parameter (from `.env`) |
| Time in | Unix seconds | naive string, UTC | `periodStart`/`periodEnd` as `yyyyMMddHHmm` **UTC** |
| Time out | one ts per row | one ts per row | **no ts per row**: a period start + resolution + numbered positions (1, 2, 3…) |
| Limits | none | 180/min | 400/min (going over = a temporary ban) |

```
                              ┌──────────────────────── TODAY ────────────────────────┐
.env (token) ──► ENTSO-E API (A65/A16, LT zone, one local day) ──► XML
             ──► parse: period start + position × resolution ──► rows {ts_utc, load_mw}
             ──► validate (pydantic) ──► good ──► count check ──► data/raw/entsoe_load_*.parquet
                                     └──► bad ──► *_quarantine.parquet
             ──► cross-check one day with entsoe-py
```

SQL equivalent: shredding XML into rows.
```sql
-- SQL Server: an XML column shredded with .nodes() / .value(), namespace declared first
WITH XMLNAMESPACES (DEFAULT 'urn:iec62325.351:tc57wg16:451-6:generationloaddocument:3:0')
SELECT DATEADD(MINUTE, 15 * (p.value('(position)[1]', 'int') - 1), @period_start_utc) AS ts_utc,
       p.value('(quantity)[1]', 'decimal(10,1)')                                       AS load_mw
FROM   @doc.nodes('/GL_MarketDocument/TimeSeries/Period/Point') AS t(p);
```

## Input -> output

| | What | Expected |
|---|---|---|
| In | `.env` | one line `ENTSOE_API_TOKEN=<uuid>`; `.env` stays out of git |
| In | `GET https://web-api.tp.entsoe.eu/api?documentType=A65&processType=A16&outBiddingZone_Domain=10YLT-1001A0008Q&periodStart=202611162200&periodEnd=202611172200&securityToken=…` | HTTP 200, a `GL_MarketDocument` |
| In | same, wrong token | **401** |
| In | same, a future date | an error with an `Acknowledgement_MarketDocument` and a "No matching data found" text (check the status in Step 1) |
| Out | local day **17 Nov** | `24 × (60 / resolution minutes)` rows: **96** if PT15M, **24** if PT60M (Step 1 tells you which); first `ts_utc` `2026-11-16 22:00+00:00` |
| Out | local day **25 Oct** / **29 Mar** | 100 / 92 (PT15M) or 25 / 23 (PT60M) |
| Out | `load_mw` | plausible Lithuanian load: roughly 900–2,000 MW |
| Out 1 | `entsoe-load --start 2026-10-01 --end 2026-10-31 --out data/raw/entsoe_load_2026-10.parquet` | 2,980 rows (PT15M: 31 × 96 + 4) or 745 (PT60M); 31 requests; 0 quarantined |
| Out 2 | Out 1 again | identical file (checksum) |
| Check | 17 Nov from your client vs entsoe-py | same values for every timestamp |

**Decisions made (to go fast):**
- **One request per local day**, like Elering: `periodStart`/`periodEnd` = `local_day_bounds_utc(day)` in the
  `yyyyMMddHHmm` format. 31 requests for October is nowhere near 400/min; no pacing needed today.
- **Output columns:** `ts_utc` (aware UTC), `load_mw` (float). One zone, so no zone column yet (Day 9 adds it
  when flows bring several).
- **Incomplete day = error** (like Elering, unlike meteo): load is one national figure; a gap is a real problem. Only
  load past days (actual load arrives with a delay of about an hour).
- **Validation like Day 6:** strict model, `load_mw` 0…5,000 MW as named constants; quarantine file rules as before.
- **Token** read from the environment by name; the run fails with a clear message if it's missing. `uv run
  --env-file .env …` loads it (no new package; Day 10 does config properly).
- Revisions (ENTSO-E corrects past values) are ignored today: Day 16 adds a lookback.

## Done when

- [ ] Token in `.env`, `git status` doesn't show `.env`
- [ ] Branch `feat/entsoe-load`; explored with `curl`; one real response saved as a test fixture
- [ ] XML → rows parser; tests on the fixture (count, first/last ts, first value)
- [ ] Day function: fetch → parse → validate → count check; tests on fake data incl. a clock-change day
- [ ] CLI `entsoe-load`: Out 1 and Out 2 as expected
- [ ] 17 Nov matches entsoe-py
- [ ] `uv run pytest` green; README; PR merged; branch deleted
- [ ] 2 lines in `docs/learning-log.md`

## Plan (about 3.5 hours)

| Step | What | Kind | Time |
|---|---|---|---|
| 0 | Token into `.env` | setup | 10 min (if the email has arrived) |
| 1 | Branch, explore with `curl`, save a fixture | setup | 25 min |
| 2 | Parse XML → rows + tests | coding | 60 min |
| 3 | One local day: fetch → parse → validate → count + tests | coding | 45 min |
| 4 | CLI `entsoe-load`, Out 1-2 | coding | 30 min |
| 5 | Cross-check with entsoe-py | setup | 15 min |
| 6 | README, PR, merge, close | setup | 20 min |

Weak points that fit today: **type at the edges** (Days 3-7): the API wants `yyyyMMddHHmm` strings at the door, the
pipeline wants aware datetimes inside; **a value computed but not kept** (every day so far): each parsed point must
end up in the returned list; **field names** (Day 7 KeyError): use your own row keys after parsing, not the XML tag
names; **edge cases first**: clock-change days are the first tests; **message ≠ content** in commits (Day 7).

## Step 0: the token (setup: full how)

### Know first: secrets in environment variables
A token is a password. It lives in `.env` (already gitignored, currently empty) and reaches Python as an
**environment variable**, never as a string in code. SQL comparison: a credential in an ODI topology / a SQL Server
credential object, not a password typed into the procedure.
**Needs:** `import os` (stdlib). `os.environ["NAME"]` raises `KeyError` if missing; `os.environ.get("NAME")` gives `None`.
```python
import os

os.environ.get("HOME")  # '/home/art'  (not today's variable, just how it looks)
```
Trap: the token goes in the URL, so **tracebacks and httpx error messages print it**. Don't paste those into a PR,
an issue or a chat without cutting the token out.

[ENTSO-E: how to get a security token](https://transparencyplatform.zendesk.com/hc/en-us/articles/12845911031188-How-to-get-security-token),
[uv run --env-file](https://docs.astral.sh/uv/reference/cli/#uv-run--env-file),
[Python: os.environ](https://docs.python.org/3.12/library/os.html#os.environ)

### Do
1. Check your email for the ENTSO-E reply to the 15 Nov request. If access is granted: log in at
   [transparency.entsoe.eu](https://transparency.entsoe.eu/) → **My Account Settings** → **Web API Security Token**
   → **Generate a new token**, copy it.
   No email yet? Send the request again (email `transparency@entsoe.eu`, subject "Restful API access", body: the
   email address of your Transparency account) and tell me: we'll do Step 2 on a hand-written XML sample meanwhile.
2. `code .env` and add one line, no quotes, no spaces: `ENTSOE_API_TOKEN=your-token-here`
3. Check: `git status` (no `.env`), `uv run --env-file .env python -c "import os; print(len(os.environ['ENTSOE_API_TOKEN']))"` → `36`.

## Step 1: explore with curl, save a fixture (setup: full how)

### Know first: the shape of the answer
The response is one document with one or more `TimeSeries`, each with a `Period`: a `timeInterval` (start, end),
a `resolution` (`PT15M` = 15 minutes, `PT60M` = 1 hour, ISO 8601 durations) and numbered `Point`s
(`position` 1, 2, 3…, `quantity` = MW). The timestamp of point *n* = period start + (n − 1) × resolution. It's a
compressed time series: like storing `start_ts` once and `ROW_NUMBER()` per value.
Two things to look for:
- **The namespace:** the root tag has `xmlns="urn:iec62325…"`. Every tag lives in it, so a search for plain
  `Point` finds nothing (the `WITH XMLNAMESPACES` in the SQL above).
- **`curveType`:** `A01` = every position is there; `A03` = a position is **left out when its value equals the
  previous one**. If you see `A03`, missing positions are not missing data.

[ENTSO-E API guide (Postman)](https://documenter.getpostman.com/view/7009892/2s93JtP3F6) (left menu: Load → Actual Total Load),
[old API guide: parameters and codes (A65, A16, area codes)](https://transparency.entsoe.eu/content/static_content/Static%20content/web%20api/Guide.html)

### Do
```bash
git switch main && git pull
git switch -c feat/entsoe-load
set -a; source .env; set +a          # loads the token into this terminal only

URL="https://web-api.tp.entsoe.eu/api?documentType=A65&processType=A16&outBiddingZone_Domain=10YLT-1001A0008Q"
curl -s "$URL&periodStart=202611162200&periodEnd=202611172200&securityToken=$ENTSOE_API_TOKEN" -o /tmp/load.xml
head -40 /tmp/load.xml
grep -c "<Point>" /tmp/load.xml
grep -E "resolution|curveType|timeInterval" -A2 /tmp/load.xml | head -20

curl -si "$URL&periodStart=202611162200&periodEnd=202611172200&securityToken=wrong" | head -1
curl -si "$URL&periodStart=202712312300&periodEnd=202801012300&securityToken=$ENTSOE_API_TOKEN" | head -20

mkdir -p tests/fixtures && cp /tmp/load.xml tests/fixtures/entsoe_load_2026-11-17.xml
```
Check yourself:
1. Resolution? So how many rows for 17 Nov, 25 Oct, 29 Mar?
2. `curveType` A01 or A03? Are all positions present?
3. `timeInterval` start/end: does it match the `periodStart`/`periodEnd` you sent?
4. Wrong token: which status? Future date: which status and which text? Will `get_with_retry` retry either of them?
5. `get_with_retry` has a 2-second timeout: how long did the real call take (`time curl …`)?

The fixture has no token in it (check: `grep -c "$ENTSOE_API_TOKEN" tests/fixtures/*.xml` → 0). Commit it.

## Step 2: XML → rows (coding: what only)

### Know first: reading XML in Python
**Needs:** `uv add lxml`, then `from lxml import etree`.
An XML document becomes a tree of elements. Each element has a tag, text and children; you can find descendants
by path and read their text (always a **string**: convert yourself). With a default namespace you pass a
prefix → URI map to every search. Not today's document, just the mechanics:
```python
from lxml import etree

xml = b'<shop xmlns="urn:x"><book><title>SQL</title><price>9.5</price></book></shop>'
root = etree.fromstring(xml)
ns = {"s": "urn:x"}
root.find("s:book/s:title", ns).text  # 'SQL'
root.find("book/title")  # None: no namespace given
```
Small hints: take the namespace from the root instead of copying the long URI; parse the resolution string
into minutes once; positions start at 1. Bytes vs text: lxml wants the response **bytes** (with an XML encoding
declaration it refuses a `str`).

[lxml tutorial: parsing from strings](https://lxml.de/tutorial.html#parsing-from-strings-and-files),
[lxml tutorial: namespaces](https://lxml.de/tutorial.html#namespaces),
[lxml tutorial: ElementPath (find/findall)](https://lxml.de/tutorial.html#elementpath)

### Do
A function that takes the XML bytes and returns a list of rows `{"ts_utc": aware datetime, "load_mw": float}`,
one per point, across every `TimeSeries`/`Period`.
Tests (read the fixture from disk, no network):

| Input | Expected |
|---|---|
| fixture 17 Nov | 96 or 24 rows (Step 1); first `ts_utc` `2026-11-16 22:00+00:00`; last = 21:45 or 21:00; first `load_mw` = the first `<quantity>` in the file |
| a tiny hand-written XML (same namespace, 1 period, 3 points, PT60M) | 3 rows, 1 hour apart |
| the same 3-hour period (`timeInterval` 3 hours long), position 2 left out (our data is `A03`) | 3 rows, row 2 = row 1's value |
| the same 3-hour period, position 3 (the **last**) left out | 3 rows, row 3 = row 2's value |

Commit.

## Step 3: one local day (coding: what only)

### Know first: nothing new, plus three traps
Same shape as Elering (Day 3 + Day 6): a fetch that only fetches, a validate-and-check function tested on fake
rows, and a thin day function that chains fetch → parse → validate. New today:
- **Time format at the door:** ENTSO-E wants `yyyyMMddHHmm` UTC strings (`202611162200`); inside, aware datetimes.
- **Timeout:** the real call took 7.1 s; `get_with_retry`'s default is 2 s → pass about 30 s for ENTSO-E.
- **Token in error messages:** an `httpx.HTTPStatusError` message contains the full URL, token included. The fetch
  catches it and raises its own error (status code + day, no URL); `raise ... from None` hides the original.
- **Quarantine `raw`:** `json.dumps` can't serialise a `datetime` → `TypeError`. Give it a fallback for unknown types.
- **Token missing** → a clear error naming `ENTSOE_API_TOKEN`. Tested with pytest's `monkeypatch.delenv`.

### Do
| Sub-step | What | Tests (no network) |
|---|---|---|
| 3a | `EntsoeLoadRow` in `models.py`: strict, `ts_utc` aware, `load_mw` 0…5,000 as named constants | boundaries: 0 / 5000 ok, -0.1 / 5000.1 rejected, naive ts rejected |
| 3b | validate + check for one day: rows outside the day dropped, bad rows quarantined, good + quarantined = `intervals_in_local_day(day)` | table below |
| 3c | fetch one day → bytes: token from env, params, timeout 30 s, errors without the token | token not set → error naming the variable |
| 3d | day function: fetch → parse → 3b → `(good, quarantined)` | real run for 17 Nov → 96 good, 0 quarantined |

| 3b case | Expected |
|---|---|
| 17 Nov, 96 good rows | 96 good, 0 quarantined |
| 25 Oct, full | 100 good |
| 29 Mar, full | 92 good |
| 17 Nov, 95 rows (last one missing) | error naming the day and the counts (95 vs 96) |
| 17 Nov, one `load_mw` = -5 | 95 good, 1 quarantined, no count error (Day 6 rule) |
| 17 Nov, 96 rows + 1 row at 22:00 on 17 Nov UTC (next local day) | 96 good: the extra row is dropped, not quarantined |

Commit after 3b and after 3d.

## Step 4: CLI (coding: what only)

`entsoe-load --start --end --out`, same options, messages and quarantine-file rules as `elering`. Run Out 1, then
Out 2 and compare checksums (`sha256sum`), file timestamps first. Commit.

Wrong looks like: 2,976 rows (the 25-hour day lost its extra hour); 3,072 (no window cut); naive `ts_utc`.

## Step 5: cross-check with entsoe-py (setup: full how)

### Know first: why compare
entsoe-py is the community client everyone uses. You built your own to learn the XML; now you prove it gives the
same numbers. SQL comparison: reconciling your hand-written extract against the vendor's export. `--with` runs it
in a throwaway environment, so it doesn't become a project dependency.
[entsoe-py on GitHub (README: EntsoePandasClient, query_load)](https://github.com/EnergieID/entsoe-py)

### Do
```bash
uv run --env-file .env --with entsoe-py python -c "
import os, pandas as pd
from entsoe import EntsoePandasClient
c = EntsoePandasClient(api_key=os.environ['ENTSOE_API_TOKEN'])
df = c.query_load('LT', start=pd.Timestamp('2026-11-17', tz='Europe/Vilnius'), end=pd.Timestamp('2026-11-18', tz='Europe/Vilnius'))
print(len(df)); print(df.head(3)); print(df.tail(2))
"
```
Compare with your 17 Nov rows: count, first and last values. Note: entsoe-py shows **Vilnius** time
(`2026-11-17 00:00+02:00` = your `2026-11-16 22:00+00:00`). Write one sentence about what entsoe-py does that
yours doesn't (and the reverse) for the PR description.

## Step 6: README, PR, merge, close (setup)

`uv run pytest`, `git status` (no `.env`, no data), push, README entry (with `uv run --env-file .env lt-grid-pulse
entsoe-load …` and a line on setting the token), PR, review from me, merge,
`git switch main && git pull && git branch -d feat/entsoe-load && git fetch --prune`. Then summary + weak points
from me, your 2 log lines, I update the tracker and lineage page.
