# Day 9 (planned Thu 26 Nov, started Tue 8 Dec 2026): ENTSO-E generation + cross-border flows

Tracker: "Generation per type A75; physical flows A11 LT-LV, LT-PL, LT-SE; reshape to long format."
Deliverable: **3 ENTSO-E datasets** (load from Day 8 + generation + flows), each with its own CLI command.
Schedule: about 8 days behind (8 Dec = planned Day 17). **Fast version** like Day 8: same scope, fewer and
bigger steps; anything you've done twice already (model, quarantine, CLI, PR) gets one line.

**Why:** `fct_energy_balance_hourly` (Day 34) answers "where did Lithuania's power come from this hour?":
**load = own generation + net imports** (± storage). Day 8 gave you load. Today brings the other two sides:
generation split by type (wind, solar, gas, pumped storage…) and physical flows over the three borders that matter
since the February 2025 Baltic synchronisation: Latvia (LV), Poland (PL, LitPol Link) and Sweden (SE4, NordBalt).

| | Load (Day 8) | Generation (today) | Flows (today) |
|---|---|---|---|
| documentType | A65 (+ processType A16) | **A75** (+ processType A16) | **A11** |
| Area params | `outBiddingZone_Domain` = LT | `in_Domain` = LT | `in_Domain` = into, `out_Domain` = out of |
| Requests per day | 1 | 1 | **6** (3 borders × 2 directions) |
| Root tag | `GL_MarketDocument` | `GL_MarketDocument` | **`Publication_MarketDocument`** (another namespace) |
| `TimeSeries` per answer | 1 | **one per production type** (some types twice, see Step 0) | 1 |
| What tells series apart | nothing | `MktPSRType/psrType` (B16 = solar, B19 = wind onshore…) | the two domains you asked for |

```
                       ┌──────────────────────────── TODAY ────────────────────────────┐
ENTSO-E A75 (1/day) ──► XML ──┐
ENTSO-E A11 (6/day) ──► XML ──┼──► ONE shared parser (Day 8's, generalised) ──► long rows + series info
ENTSO-E A65 (1/day) ──► XML ──┘        │
                                       ├──► load:       ts_utc, load_mw                      (unchanged, byte-identical)
                                       ├──► generation: ts_utc, psr_type, is_consumption, quantity_mw
                                       └──► flows:      ts_utc, from_zone, to_zone, flow_mw
                       validate (pydantic) + count check per series ──► data/raw/entsoe_{generation,flows}_*.parquet
```

SQL equivalent: today's raw tables are **long** (one row per timestamp × series). entsoe-py hands you **wide**
(a column per type). Long is what you load into a warehouse; wide is a report.
```sql
-- wide -> long: what your parser produces directly, and what entsoe-py's output needs for the cross-check
SELECT ts_utc, psr_type, quantity_mw
FROM   gen_wide
UNPIVOT (quantity_mw FOR psr_type IN ([B01], [B04], [B10], [B16], [B19])) AS u;

-- the key of a long table is EVERY column that tells rows apart, not just the timestamp
ALTER TABLE raw.entsoe_generation ADD PRIMARY KEY (ts_utc, psr_type, is_consumption);
ALTER TABLE raw.entsoe_flows      ADD PRIMARY KEY (ts_utc, from_zone, to_zone);
```

## Input -> output

| | What | Expected |
|---|---|---|
| In | `GET …/api?documentType=A75&processType=A16&in_Domain=10YLT-1001A0008Q&periodStart=202611162200&periodEnd=202611172200&securityToken=…` | 200, a `GL_MarketDocument` with several `TimeSeries` |
| In | `GET …/api?documentType=A11&in_Domain=10YLV-1001A00074&out_Domain=10YLT-1001A0008Q&periodStart=…&periodEnd=…` | 200, a `Publication_MarketDocument`: flow **LT → LV** |
| Out | generation, local day 17 Nov | 11 series × 96 = **1,056** rows (all PT15M; Step 0 results) |
| Out | flows, local day 17 Nov | 6 directions × 96 = **576** rows (all PT15M) |
| Out | 25 Oct / 29 Mar | every series has 100 / 92 rows |
| Out | values | all ≥ 0 MW. Rough sizes: wind up to ~1,500, solar up to ~1,500 (0 at night), Kruonis pumping up to ~900, NordBalt and LT-LV up to ~700-1,300, LitPol up to ~500 |
| Out 1 | `entsoe-generation --start 2026-10-01 --end 2026-10-31 --out data/raw/entsoe_generation_2026-10.parquet` | 31 requests (~10 min); 11 × 2,980 = **32,780** rows if all 11 series report every day (a series missing on some day = fewer, not an error); 0 quarantined |
| Out 2 | `entsoe-flows --start 2026-10-01 --end 2026-10-31 --out data/raw/entsoe_flows_2026-10.parquet` | 186 requests (5-24 s each: **~50 min**, run it in a second terminal); 6 × 2,980 = **17,880** |
| Out 3 | Out 1, Out 2 again | identical files (checksums) |
| Out 4 | `entsoe-load` for October after the refactor | **byte-identical** to `data/raw/entsoe_load_2026-10.parquet` from Day 8 |
| Check | 17 Nov generation and LT→LV flow vs entsoe-py | same values |

**Decisions made (to go fast):**
- **One shared parser.** Day 8's `parse_entsoe_load_xml` already handles namespaces, periods, resolutions and A03
  gaps. It becomes generic: every row also carries the identity of the `TimeSeries` it came from. Load keeps its
  output exactly (regression check, as on Days 6 and 7).
- **Codes stay codes** in the raw layer: `psr_type` = `B19`, zones = EIC codes (`10YLV-1001A00074`). Readable names
  come as dbt seeds on Day 35, like a lookup table you join later instead of hard-coding names in the extract.
- **Flows: one row per direction, never netted here.** LT→LV and LV→LT are both kept (both ≥ 0). Net import per
  border is a model (Day 33), not an ingest job.
- **Generation: consumption is kept, flagged.** Pumped storage (Kruonis) and batteries both produce and consume;
  ENTSO-E sends their consumption as a second `TimeSeries` with the same `psrType` (Step 0 shows you how to tell them
  apart). `is_consumption = True` on those rows.
- **Count check per series:** every series must have the full day (`intervals_in_local_day(day, resolution)`).
  Generation: a production type that sends nothing at all that day is **not** an error (types vary). Flows: all 6
  directions **must** be there.
- **Duplicates:** checked on the full key (SQL above), not on `ts_utc` alone.
- **Validation:** strict models like Day 8; MW 0…5,000 as named constants; quarantine rules as before.
- **Same file rules as `entsoe-load`:** one request per local day per direction, past days only, `--out`, quarantine
  file next to it. Monthly chunks and a 2-year backfill are Day 10.

## Done when

- [ ] Branch `feat/entsoe-gen-flows`; generation and one flow explored with `curl`; two fixtures saved, no token in them
- [ ] Shared parser: rows carry series identity; all Day 8 tests still green; October load file byte-identical
- [ ] Generation: params, model, per-series validation, day function; tests incl. a consumption series and a clock-change day
- [ ] Flows: params per direction, model, validation (6 directions × full day), day function; tests
- [ ] CLI `entsoe-generation` and `entsoe-flows`: Out 1-3 as expected
- [ ] 17 Nov matches entsoe-py (generation + LT→LV)
- [ ] `uv run pytest` green; README; PR merged; branch deleted
- [ ] 2 lines in `docs/learning-log.md`

## Plan (about 4.5 hours)

| Step | What | Kind | Time |
|---|---|---|---|
| 0 | Branch, explore with `curl`, save 2 fixtures | setup | 25 min |
| 1 | Generalise the parser, load stays identical | coding | 50 min |
| 2 | Generation: params, model, validate, day function + tests | coding | 60 min |
| 3 | Flows: params, model, validate, day function + tests | coding | 50 min |
| 4 | CLI `entsoe-generation`, `entsoe-flows`; Out 1-4 | coding | 40 min |
| 5 | Cross-check with entsoe-py (wide → long) | setup | 15 min |
| 6 | README, PR, merge, close | setup | 20 min |

Weak points that fit today: **callers not updated after a change** (Days 6, 7): Step 1 changes the parser's output,
so everything that uses it (load validation, tests, CLI) must still work; run the full test suite after each change.
**A value computed but not kept** (every day): each series' rows must reach the returned list. **Field names**
(Day 7 KeyError): after parsing, use *your* keys (`psr_type`), not XML tag names (`MktPSRType`). **Message ≠ content**
(Days 7, 8): `git diff --staged` before every commit. **Module-level leftovers** (Days 5, 7, 8, three times
yesterday): no `print(...)` or test calls at the top level of `entsoe.py`.
Week 1 practice tasks (`docs/days/week01_practice.md`) are still open; Week 2 tasks come at the Day 10 close.

## Step 0: explore generation and flows, save fixtures (setup: full how)

### Know first: series identity
Yesterday's answer had one `TimeSeries`, so a point's timestamp was all you needed. Today an answer has many, and
each `TimeSeries` carries the fields that say **what** it measures, next to its `Period`:
- generation: `<MktPSRType><psrType>B19</psrType></MktPSRType>` (the production type), and **either**
  `inBiddingZone_Domain.mRID` (the area produces) **or** `outBiddingZone_Domain.mRID` (the area *consumes*: pumping
  water up at Kruonis, charging batteries);
- flows: `in_Domain.mRID` (power goes into) and `out_Domain.mRID` (power comes out of).

SQL comparison: a header/lines document (order header + order lines). Each line inherits the header's columns;
today's rows inherit the `TimeSeries` columns.

Not today's document, just the shape:
```xml
<TimeSeries>
  <MktPSRType><psrType>B16</psrType></MktPSRType>      <!-- series identity -->
  <Period> … <Point><position>1</position><quantity>0</quantity></Point> … </Period>
</TimeSeries>
```

[ENTSO-E API guide (Postman)](https://documenter.getpostman.com/view/7009892/2s93JtP3F6) (left menu: Generation →
Actual Generation per Production Type; Transmission → Cross-Border Physical Flows),
[old API guide: codes (PsrType, DocumentType, Areas)](https://transparency.entsoe.eu/content/static_content/Static%20content/web%20api/Guide.html)
(Appendix A: "A.5 PsrType", "A.10 Areas").

### Do
```bash
git switch main && git pull
git switch -c feat/entsoe-gen-flows
set -a; source .env; set +a

API="https://web-api.tp.entsoe.eu/api"
DAY="periodStart=202611162200&periodEnd=202611172200&securityToken=$ENTSOE_API_TOKEN"
LT=10YLT-1001A0008Q; LV=10YLV-1001A00074; PL=10YPL-AREA-----S; SE4=10Y1001A1001A47J

# generation per type
curl -s "$API?documentType=A75&processType=A16&in_Domain=$LT&$DAY" -o /tmp/gen.xml
grep -c "<TimeSeries>" /tmp/gen.xml
grep -oE "<psrType>B[0-9]+</psrType>" /tmp/gen.xml | sort | uniq -c
grep -oE "(in|out)BiddingZone_Domain.mRID[^>]*>[^<]*" /tmp/gen.xml | sort | uniq -c
grep -oE "<resolution>[^<]*" /tmp/gen.xml | sort | uniq -c
grep -oE "<curveType>[^<]*" /tmp/gen.xml | sort | uniq -c

# one flow: LT -> LV (out of LT, into LV)
curl -s "$API?documentType=A11&in_Domain=$LV&out_Domain=$LT&$DAY" -o /tmp/flow.xml
head -25 /tmp/flow.xml
grep -c "<Point>" /tmp/flow.xml
grep -oE "<resolution>[^<]*" /tmp/flow.xml | sort | uniq -c

# the other five directions: just the point counts
for pair in "$LT $LV" "$PL $LT" "$LT $PL" "$SE4 $LT" "$LT $SE4"; do
  set -- $pair
  echo "into $1 out of $2: $(curl -s "$API?documentType=A11&in_Domain=$1&out_Domain=$2&$DAY" | grep -c '<Point>') points"
done

cp /tmp/gen.xml  tests/fixtures/entsoe_generation_2026-11-17.xml
cp /tmp/flow.xml tests/fixtures/entsoe_flow_LT-LV_2026-11-17.xml
grep -c "$ENTSOE_API_TOKEN" tests/fixtures/*.xml     # every file: 0
```
Check yourself (write the answers down, Steps 2-4 depend on them):
1. How many generation `TimeSeries`, and which `psrType`s? Does any `psrType` appear **twice**? What differs between
   the two (the `in…`/`out…BiddingZone_Domain` lines)?
2. Resolution of generation and of flows: all PT15M, all PT60M, or mixed? So how many rows for 17 Nov in each dataset?
3. Does any direction return 0 points or an error? (A border with no flow should still send zeros.)
4. Flow root tag and namespace: different from load. Will Day 8's parser care? (Look at how it gets the namespace.)
5. Pick one hour: is the LT→LV quantity and the LV→LT quantity both > 0 at the same time, or is one of them 0?

Commit the two fixtures.

### Step 0 results (17 Nov, analysed 8 Dec)
| Question | Answer |
|---|---|
| Generation series | **11** `TimeSeries`, 9 `psrType`s: B01, B04, B10, B11, B16, B17, B19, B20, B25 |
| Twice-seen types | **B10** (hydro pumped storage, Kruonis) and **B25** (energy storage, batteries): second series has `outBiddingZone_Domain.mRID` = LT (consumption) instead of `inBiddingZone_Domain.mRID` |
| Resolution / curve | every series in both datasets **PT15M, A03**. 17 Nov: generation 1,056 rows, flows 576 |
| A03 gaps | many: B10 consumption sent 15 points of 96; **LT→LV sent 1 point** (0 MW all day) → 96 rows of 0 |
| Flow document | root `Publication_MarketDocument`, another namespace; the Day 8 parser reads the namespace from the root, so it works |
| Directions | all 6 answer; on no border are both directions > 0 in the same interval |
| Errors seen | one **HTTP 599** gateway timeout (body is **JSON**, not XML); a retry succeeded. `get_with_retry` retries 5xx |
| Timing | flow calls 5-24 s each; 24 s is close to the 30 s timeout |
| Sanity | day averages: generation 1,343 − storage charging 95 + imports 876 − exports 390 = 1,734 MW vs load 1,673 MW (within 4%) |

Generation per series (17 Nov; "points sent" < 96 = A03 gaps, filled to 96 rows):

| psrType | What | Series | Points sent | Rows | Min–max MW |
|---|---|---|---|---|---|
| B01 | Biomass | generation | 27 | 96 | 20–20 |
| B04 | Fossil gas | generation | 96 | 96 | 25–41 |
| **B10** | Hydro pumped storage (Kruonis) | generation | 36 | 96 | 0–643 |
| **B10** | | **consumption** | 15 | 96 | 0–444 |
| B11 | Hydro run-of-river | generation | 96 | 96 | 24–50 |
| B16 | Solar | generation | 37 | 96 | 0–219 |
| B17 | Waste | generation | 96 | 96 | 113–117 |
| B19 | Wind onshore | generation | 96 | 96 | 476–1,635 |
| B20 | Other | generation | 96 | 96 | 30–264 |
| **B25** | Energy storage (batteries) | generation | 96 | 96 | 0–235 |
| **B25** | | **consumption** | 96 | 96 | 3–255 |

Flows per direction (17 Nov):

| From → to | Points sent | Rows | Min–max MW | Avg MW |
|---|---|---|---|---|
| LT → LV | **1** | 96 | 0–0 | 0 |
| LV → LT | 96 | 96 | 435–998 | 773 |
| LT → PL | 74 | 96 | 0–320 | 123 |
| PL → LT | 32 | 96 | 0–240 | 33 |
| LT → SE4 | 52 | 96 | 0–700 | 267 |
| SE4 → LT | 36 | 96 | 0–574 | 71 |

## Step 1: one shared parser (coding: what only)

### Know first: generalise without changing behaviour (a refactor)
A **refactor** changes the shape of the code, not what it produces. You prove that with the tests you already have
plus a regression run: yesterday's October load file must come out byte-identical. SQL comparison: replacing three
copy-pasted ETL mappings with one reusable mapping (an ODI reusable mapping / a view the others select from), then
reconciling row for row against the old output.

What changes: the parser keeps every point, but each row now also says which series it came from. What a caller
gets back for load must not change (the load function still returns `{"ts_utc", "load_mw"}` rows to its validator).

Small hints: a series field that isn't in this document (no `psrType` in a load or flow answer) is `None`, not an
error. Read the identity once per `TimeSeries`, not once per point. The namespace comes from the root, so the
different flow namespace should already be fine.

[lxml tutorial: ElementPath (find/findall)](https://lxml.de/tutorial.html#elementpath),
[Martin Fowler: Refactoring (definition)](https://martinfowler.com/bliki/DefinitionOfRefactoring.html)

### Do
1. The generic parser: XML bytes in → list of rows, one per point (A03 gaps filled as now), each row:
   `ts_utc`, `quantity_mw`, `psr_type`, `in_domain`, `out_domain`.
   - `in_domain` = the series' `inBiddingZone_Domain.mRID` **or** `in_Domain.mRID`, whichever it has; same for `out_domain`.
     (Load has `outBiddingZone_Domain`, generation one of the two `…BiddingZone…`, flows `in_Domain`/`out_Domain`.)
2. Load goes through it and still produces exactly the same rows as before.
3. Tests (fixtures, no network):

| Input | Expected |
|---|---|
| Day 8 tests, unchanged | all green (only the function names they call may change) |
| generation fixture | rows = sum over series of their point counts after filling; every row has a `psr_type`; the twice-seen type has rows with `in_domain` = LT **and** rows with `out_domain` = LT |
| flow fixture | 96 or 24 rows; `in_domain` = LV, `out_domain` = LT, `psr_type` None |
| hand-written XML with 2 `TimeSeries` (B16, B19), 3 points each, PT60M | 6 rows; the B16 rows carry B16, the B19 rows B19 (identity not leaking from one series to the next) |

4. Regression: rerun `entsoe-load` for October to a **new** file, `sha256sum` both. Check the new file's timestamp first
   (Day 6 lesson).

Commit.

## Step 2: generation (coding: what only)

### Know first: the key of a long table
In wide form every type is a column, so "one value per timestamp per type" is guaranteed by the shape. In long form
nothing guarantees it: you check it. The key is every column that tells rows apart: `(ts_utc, psr_type,
is_consumption)`. Checking duplicates on `ts_utc` alone (yesterday's check) would reject every normal day, because
each timestamp now appears once per series. The count check moves the same way: per series, not per day.
SQL comparison:
```sql
-- per-series completeness: the GROUP BY is the series key without ts_utc
SELECT psr_type, is_consumption, COUNT(*) FROM gen_day GROUP BY psr_type, is_consumption
HAVING COUNT(*) <> 96;
```
**Needs:** nothing new to install. A dict keyed by a tuple is allowed: `counts[("B10", True)]` (tuples can be dict keys,
lists can't).

Traps: `is_consumption` from the domain fields: the series is consumption when it has an **out** domain, not when
`in_domain` is missing because of a typo (check your test covers both). `strict=True` and a `bool` field: pass a real
`True`/`False`, not `"true"`.

[pydantic: strict mode](https://docs.pydantic.dev/latest/concepts/strict_mode/),
[Python tutorial: tuples as dict keys](https://docs.python.org/3.12/tutorial/datastructures.html#dictionaries)

### Do
| Sub-step | What | Tests (no network) |
|---|---|---|
| 2a | params for one Vilnius day (A75, A16, `in_Domain` = LT, same `yyyyMMddHHmm` window) | 17 Nov → `202611162200`/`202611172200`; 25 Oct window is 25 hours |
| 2b | `EntsoeGenerationRow` (strict): `ts_utc` aware, `psr_type` str, `is_consumption` bool, `quantity_mw` 0…5,000 named constants | boundaries as Day 8; missing `psr_type` rejected |
| 2c | generic rows → generation rows (`psr_type`, `is_consumption`, `quantity_mw`) | the fixture's twice-seen type → one series flagged True, one False |
| 2d | validate one day: outside-day rows dropped, bad rows quarantined, duplicates on the full key = error, each series = full day | table below |
| 2e | fetch (reuse Day 8's fetch: it should take the params instead of building load params itself) → parse → 2c → 2d | real run 17 Nov: count from Step 0, 0 quarantined |

| 2d case | Expected |
|---|---|
| 17 Nov, 2 series × 96 | 192 good |
| 25 Oct, 2 series × 100 | 200 good |
| 17 Nov, series B19 has 95 rows | error naming the day, `B19` and 95 vs 96 |
| 17 Nov, B10 generation + B10 consumption, 96 each | 192 good, no duplicate error |
| 17 Nov, the same (ts, B19, False) twice | duplicate error |
| one `quantity_mw` = -1 | quarantined, no count error |

Day 8's fetch change (2e) is a "callers not updated" risk: load must still work after it (rerun the load tests).
Commit after 2b, 2d and 2e.

## Step 3: flows (coding: what only)

### Know first: directions and the 6-request day
A border has two directions, each its own request (`out_Domain` → `in_Domain`). For one day you send six requests and
concatenate the rows: the result is one long table keyed by `(ts_utc, from_zone, to_zone)`. Mapping: `from_zone` =
`out_domain`, `to_zone` = `in_domain`. A naming slip here flips every import into an export, and no test with made-up
zones will notice: test with the real codes and the Step 0 direction (LT→LV fixture: `from_zone` = LT).
SQL comparison: six `INSERT … SELECT` from the same source with a different `WHERE`, or one `UNION ALL`.

The borders are a constant list of `(from, to)` pairs in `entsoe.py`; the loop over them lives in the day function,
not in the CLI (the CLI should look like the other two commands).

### Do
| Sub-step | What | Tests (no network) |
|---|---|---|
| 3a | params for one direction and one day (A11, `in_Domain`, `out_Domain`, window) | LT→LV 17 Nov → `in_Domain` = LV, `out_Domain` = LT |
| 3b | `EntsoeFlowRow` (strict): `ts_utc`, `from_zone`, `to_zone`, `flow_mw` 0…5,000 | boundaries; `from_zone == to_zone` rejected (a flow from a zone to itself is a bug) |
| 3c | validate one day: outside-day rows dropped, bad rows quarantined, duplicates on the full key, **each of the 6 directions** = full day | table below |
| 3d | day function: 6 × (fetch → parse → map) → 3c | real run 17 Nov: 576 or 144 good |

| 3c case | Expected |
|---|---|
| 6 directions × 96 | 576 good |
| 5 directions × 96 (LT→SE4 missing) | error naming the missing direction |
| 29 Mar, 6 × 92 | 552 good |
| one direction 95 rows | error naming the direction and 95 vs 96 |

Commit after 3b and 3d.

## Step 4: CLI (coding: what only)

`entsoe-generation` and `entsoe-flows`: same options, messages and quarantine rules as `entsoe-load`. Each day's
message shows its row count. Run Out 1, start Out 2 in a second terminal (about 50 minutes), run Out 4 meanwhile,
then Out 3 (checksums, file timestamps first). Commit.

Wrong looks like: generation October not a multiple of 2,980 per series (a lost 25th hour or a missing series); flows
17,856 (one direction short on the 25-hour day); 0 quarantined but a "duplicate" error on every day (key without
`psr_type`); every flow from LT (from/to swapped).

If the three commands now repeat the same loop-and-write code, that's fine for today. Noted for Day 10 (config,
backfill), not a detour now.

## Step 5: cross-check with entsoe-py (setup: full how)

### Know first: wide vs long
entsoe-py returns generation **wide**: one column per type, plus a second column level ("Actual Aggregated" /
"Actual Consumption") for types that also consume. Yours is long. To compare, look up the same cells: your row
`(2026-11-16 22:00 UTC, B19, False)` = their row `2026-11-17 00:00+02:00`, column `Wind Onshore` / `Actual
Aggregated`. entsoe-py also resamples or relabels some things; note anything that differs.
[entsoe-py README: query_generation, query_crossborder_flows](https://github.com/EnergieID/entsoe-py#entsoepandasclient)

### Do
```bash
uv run --env-file .env --with entsoe-py python -c "
import os, pandas as pd
from entsoe import EntsoePandasClient
c = EntsoePandasClient(api_key=os.environ['ENTSOE_API_TOKEN'])
s, e = pd.Timestamp('2026-11-17', tz='Europe/Vilnius'), pd.Timestamp('2026-11-18', tz='Europe/Vilnius')
g = c.query_generation('LT', start=s, end=e)
print(g.shape); print(g.columns.tolist()); print(g.head(3).T)
f = c.query_crossborder_flows('LT', 'LV', start=s, end=e)
print(len(f)); print(f.head(3))
"
```
Compare with your 17 Nov rows: number of types, first values for 2-3 types incl. a consumption one, LT→LV first
values. One sentence for the PR: what entsoe-py does that yours doesn't, and the reverse.

## Step 6: README, PR, merge, close (setup)

`uv run pytest`, `git status` (no `.env`, no data), push, README entries for both commands (output columns table,
rows per day, the consumption flag, the direction meaning, the 6-requests timing), PR, review from me, merge,
`git switch main && git pull && git branch -d feat/entsoe-gen-flows && git fetch --prune`. Then summary + weak
points from me, your 2 log lines, I update the tracker and lineage page.

## Follow-ups (not today)

- **Day 10:** a `TypedDict` for the shared parser's row (per-key types), so Pylance stops flagging the remaps'
  return hints ("list[dict[str, datetime | float | str | None]] is not assignable…"). Accepted for now: runtime
  and tests are fine, pydantic checks the real types at validation.
- **Day 19 (Testing ingestion): ENTSO-E parser/remap tests need a refactor.** Today the parser tests only check
  `ts_utc` and `quantity_mw` (`test_rows_from_every_period_are_kept` was cut to those two columns). Not tested yet:
  series identity (`psr_type`, `in_domain`, `out_domain`) on the generation and flow fixtures; `None` when a
  document has no identity; identity not leaking from one `TimeSeries` to the next; the load remap
  (`rename_entsoe_load`: exactly `ts_utc`, `load_mw`); the offline chain parse → remap → validate on the load
  fixture. Keep them short and in the existing style.

## Time log

| Date | Session | Notes |
|---|---|---|
| Tue 8 Dec | 10:22 – ~16:15 (breaks ~12:00–12:25, ~13:25–13:44) | Steps 0, 1, 2a |
| Wed 9 Dec | 08:46 – 10:44 | Step 2b–2d (model, align, per-series validation + tests) |
| Wed 9 Dec | pause 10:44 – 11:36 (52 min) | |
| Wed 9 Dec | 11:36 – 12:44 | 2e, 3a, 3b, entsoe.py reorder |
| Wed 9 Dec | break 12:44 – 12:59 (15 min) | |
| Wed 9 Dec | 12:59 – 13:08 | 3c `align_entsoe_flows` |
| Wed 9 Dec | 13:08 | session ended (break became end of day) |
| Thu 10 Dec | 11:40 – ~15:40 | 3c–3e, flow tests, Step 4 CLI, October runs, sort fix (break ~13:25–14:05?) |
| Thu 10 Dec | idle from ~15:40 | resume: generation/flows `_v4` reruns + checksum, commit CLI + sort |
