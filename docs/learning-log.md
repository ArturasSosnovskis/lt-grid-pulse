# Learning log

## Day 1 (Mon 16 – Tue 17 Nov 2026): Python basics

- **Worked:** Tried mapping Python to SQL logic as a start: list comprehensions = SELECT/WHERE, `defaultdict(list)` = GROUP BY, `dict.get()` = LEFT JOIN, looping while storing the previous value = LAG, `+=` in a loop = running SUM. Created a set of functions (avg/max/first-hour-above per hour range) that return `None` for "no data".
- **Broke:** NULL handling is something to remember. `None > an actual number` crashes, and therefore `is not None` is needed first as a first check.
Functions return `None` when a branch of the flow control in it has no `return`. A `for` loop variable named `prices` overwrote a variable outside the for loop because there's no block scope.

## Day 2 (Tue 17 – Wed 18 Nov 2026): Time module in Python, pytest tests

- **Worked:** Built a time related module `timez.py` with functions to parse ISO strings to UTC, convert from local time to UTC and vice versa, get UTC start and end datetimes for a local timezone date, calculate intervals in minutes for a given day. Wrote pytests, including daylight saving edge cases.
- **Broke:** Problems with timezone conversions and calculating day bounds - firstly, need to find the bound in local time, only then convert to UTC. The test took the longest to work out, especially the part what each test should check and how it should do that.

## Day 3 (Wed 18 – Thu 19 Nov 2026): Elering data ingestion

- **Worked:** Built a module `elering.py` with functions to ingest data from Elering via API call, filter and clean up the received data, with checks for incomplete days, `None` prices and a 200 response that still says `success: false`.
- **Broke:** I still don't quite understand the HTTP part of the code, error handling is still fuzzy in my mind, and edge cases are something I still forget.

## Day 4 (Thu 19 – Fri 20 Nov 2026): Jupyter notebook pandas exercises

- **Worked:** Jupyter notebook setup in the project. Whole month fetch for October 2026 of LT Elering data. 10 SQL -> pandas exercises done, with reconciliation against a DST day with previously created functions.
- **Broke:** Pandas quirks (a lot of them): index specifics, dict with a single row does not become a DataFrame unless index is specified. Took way longer than expected on exercises, rushed through the last ones to save time. I blame pandas syntax, that is very inconsistent. In the age of AI generated code, readability and consistency is key, so I would prioritize investigating easier approaches (like Polars) to use in future projects. Not all on pandas though: some of my old mistakes repeated (calculating results but not storing them, variables overwritten). Jupyter notebook kernel state that needs a full reload introduces errors, and takes time to analyze. Wasted time detouring into an `elering.py` refactoring mid-exercise. Dropped it and reverted, which is a great reminder of prioritization and MVP seeking, rather than code you are happy with. 

## Day 5 (Fri 20 – Sun 22 Nov 2026): CLI + Git workflow, tag v0.1
- **Worked:** Created my first feature branch instead of committing to main: PR with a description, review, a merge commit and a v0.1 tag. Packaged the code as a terminal command, `uv run lt-grid-pulse elering --start --end --out`. Updated the README with a detailed project description.
- **Broke:** Had a hard time understanding where Python imports start, so mapping `lt_grid_pulse:app` and `cli:app` both failed before `lt_grid_pulse.cli:app` worked. Old mistakes reappeared: an exception built without `raise`, and hard-coded values from quick testing left inside a function, overwriting its parameters. This week I was behind a few hours, and caught up on Sunday.

## Day 6 (Mon 23 Nov 2026): Validation with pydantic, quarantine file
- **Worked:** Added type hints to all functions and a strict pydantic model for raw Elering rows. Bad rows now go to a separate quarantine file with reasoning instead of crashing or reaching the output; Comaparison made - October output stayed identical to v0.1. Spotted that rows must be filtered to the day before validating, because Elering sends one extra next-day row. PR #2 merged via the GitHub web UI.
- **Broke:** Type hints took a few rounds. Old mistakes again: a list built but not returned, a method used instead of its value (`with_stem` vs `stem`). A git typo (`-am mend` instead of `--amend`) made an extra commit. Switched to easy mode for the last steps to finish in one evening.

## Day 7 (Wed 25 Nov – Thu 3 Dec 2026): meteo.lt weather client
- **Worked:** Moved the retry loop into one shared helper (October Elering file stayed identical). Built the meteo.lt client: station check, hourly observations cut to Vilnius local days from two UTC dates (24/25/23 rows on normal and clock-change days), last-24-hours fetch, nulls kept as missing, bad rows quarantined, and a paced CLI (`meteo-observations`). Added the long-term forecast as a snapshot: the file name carries the forecast creation time, so a rerun of the same forecast overwrites an identical file and a new forecast gets a new one. Reruns of both commands give byte-identical files (checked with checksums); 95 tests green.
- **Broke:** Reruns weren't identical at first: stations and places were sets, and Python loops over a set in a different order every run. Switching to lists then broke code that used set operations and a type hint. Old repeats: a computed path not kept (`with_stem`), so the message printed the wrong file; a `KeyError` from using the API's field name instead of my own renamed key; a commit message describing a change that wasn't in the commit. Ran over a week (no work some days), now about 6 days behind the plan.


## Day 8 (Thu 3 Dec – Mon 7 Dec 2026): ENTSO-E actual load (XML)
- **Worked:** First XML source and first secret: the API token lives in `.env` and never appears in errors (checked with a wrong token). Built an XML parser that rebuilds 15-minute timestamps from a period start and numbered points, and fills points ENTSO-E leaves out when the value doesn't change. Added a validation model, a one-day check (rows outside the day dropped, bad rows quarantined, incomplete or duplicated days stop the run) and the `entsoe-load` command: October 2026 gave 2,980 rows (100 on 25 Oct), 0 quarantined, a rerun gave a byte-identical file, and 17 Nov matched entsoe-py exactly. PR #4 merged, 125 tests green.
- **Broke:** XML was new: namespaces, `.text` on a container being only whitespace, and needing bytes instead of text all took time, and I needed the full solution for the fill loop. `append` instead of `extend` in the CLI, swapped model bounds, still quite vague commit messages. Took a lot of time (three sessions); about 8 days behind the plan now.


## Day 9 (Tue 8 – Fri 11 Dec 2026): ENTSO-E generation + cross-border flows
- **Worked:** Made the ENTSO-E XML parser shared: every row now carries its series (production type, zones), and the October load file stayed byte-identical. Added generation per production type as a long table and flows on all three borders, both directions, 6 requests per day. New `entsoe-generation` and `entsoe-flows` commands. Sorting the rows made reruns identical (checksums), and 17 Nov matched entsoe-py cell for cell. PR #5 merged, 162 tests green.
- **Broke:** Generation reruns weren't identical and additional sorting was needed. An empty generation day for the future dates passed silently. I only checked the series that arrived; caught in the review. Still hard to adequately write short and understandable commit messages and PR descriptions. Ready hard to formulate README changes. Old repeats: a push without `-u` that never reached GitHub, and stopping the entsoe-py check at matching counts. Four sessions against a 4.5-hour plan; about 11 working days behind now.
