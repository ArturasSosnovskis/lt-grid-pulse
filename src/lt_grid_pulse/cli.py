import typer
import time
import pandas as pd
from pathlib import Path
from datetime import date, timedelta, datetime
from typing import Annotated
from lt_grid_pulse.utils.timez import dates_in_period
from lt_grid_pulse.ingest.elering import (
    fetch_elering_api_nps_controller,
    parse_and_filter,
)

from lt_grid_pulse.ingest.meteo import (
    fetch_meteo_api_get_stations,
    fetch_meteo_data_per_station,
    check_stations_exist,
    cut_local_day,
    fetch_forecast,
    STATION_CODES,
    PLACE_CODES,
)
from lt_grid_pulse.ingest.entsoe import (
    ingest_load_day,
    ingest_generation_day,
    ingest_flows_day,
)

# meteo.lt allows 180 requests/min → 1 request per 1/3 of a  second
METEO_PAUSE_BETWEEN_REQUESTS = 1 / 3

app = typer.Typer()


@app.command()
def elering(
    start: Annotated[
        date,
        typer.Option(help="Start date (Vilnius Local Time) of the requested period."),
    ],
    end: Annotated[
        date,
        typer.Option(
            help="End date (inclusive, also Vilnius Local Time) of the requested period."
        ),
    ],
    out: Annotated[Path, typer.Option(help="Path to which the output file is saved.")],
):
    """Fetch Elering LT electricity prices for a date range and store them to a Parquet file."""

    try:
        days = dates_in_period(start, end)
    except ValueError as exc:
        raise typer.BadParameter(message=str(exc))

    out.parent.mkdir(exist_ok=True, parents=True)

    all_good_rows = []
    all_quarantined_rows = []
    for day in days:
        daily_dataset = fetch_elering_api_nps_controller(day)
        good_rows, quarantined_rows = parse_and_filter(day, daily_dataset)
        all_good_rows.extend(good_rows)
        all_quarantined_rows.extend(quarantined_rows)
        print(
            f"{day}: {len(good_rows)} rows returned, {len(quarantined_rows)} rows quarantined"
        )

    all_good_rows_df = pd.DataFrame(all_good_rows)
    all_good_rows_df.to_parquet(out, index=False)
    print(f"Wrote {len(all_good_rows_df)} rows to: {out}")

    quarantine_out = out.with_stem(f"{out.stem}_quarantine")
    if len(all_quarantined_rows) > 0:
        all_quarantined_rows_df = pd.DataFrame(all_quarantined_rows)
        all_quarantined_rows_df.to_parquet(quarantine_out, index=False)
        print(f"Quarantined {len(all_quarantined_rows_df)} rows to: {quarantine_out}")
    else:
        quarantine_out.unlink(
            missing_ok=True
        )  # remove a stale file from an earlier run
        print("No rows quarantined")


@app.command()
def meteo_observations(
    start: Annotated[
        date,
        typer.Option(help="Start date (Vilnius Local Time) of the requested period."),
    ],
    end: Annotated[
        date,
        typer.Option(
            help="End date (inclusive, also Vilnius Local Time) of the requested period."
        ),
    ],
    out: Annotated[Path, typer.Option(help="Path to which the output file is saved.")],
):
    """Fetch Meteo.lt weather measurements observations for a date range and store them to a Parquet file."""

    request_count = 0
    t0 = time.perf_counter()
    try:
        utc_dates = dates_in_period(start - timedelta(days=1), end)
        local_days = dates_in_period(start, end)
    except ValueError as exc:
        raise typer.BadParameter(message=str(exc))

    check_stations_exist(
        wanted_codes=STATION_CODES, stations=fetch_meteo_api_get_stations()
    )
    time.sleep(METEO_PAUSE_BETWEEN_REQUESTS)
    request_count += 1

    out.parent.mkdir(exist_ok=True, parents=True)

    all_good_rows = []
    all_quarantined_rows = []

    for station in STATION_CODES:
        previous_day_rows = fetch_meteo_data_per_station(
            station_code=station, date_utc=utc_dates[0]
        )
        time.sleep(METEO_PAUSE_BETWEEN_REQUESTS)
        request_count += 1

        for local_day, utc_date in zip(local_days, utc_dates[1:]):
            current_day_rows = fetch_meteo_data_per_station(
                station_code=station, date_utc=utc_date
            )
            time.sleep(METEO_PAUSE_BETWEEN_REQUESTS)
            request_count += 1

            good_rows, quarantined_rows = cut_local_day(
                station_code=station,
                local_day=local_day,
                raw_rows=previous_day_rows + current_day_rows,
            )

            all_good_rows.extend(good_rows)
            all_quarantined_rows.extend(quarantined_rows)
            print(
                f"{station}: {local_day} -> {len(good_rows)} rows returned, {len(quarantined_rows)} rows quarantined"
            )
            previous_day_rows = current_day_rows
    all_good_rows_df = pd.DataFrame(all_good_rows)
    all_good_rows_df.to_parquet(out, index=False)
    print(f"Wrote {len(all_good_rows_df)} rows to: {out}")

    quarantine_out = out.with_stem(f"{out.stem}_quarantine")
    if len(all_quarantined_rows) > 0:
        all_quarantined_rows_df = pd.DataFrame(all_quarantined_rows)
        all_quarantined_rows_df.to_parquet(quarantine_out, index=False)
        print(f"Quarantined {len(all_quarantined_rows_df)} rows to {quarantine_out}")
    else:
        quarantine_out.unlink(
            missing_ok=True
        )  # remove a stale file from an earlier run
        print("No rows quarantined")

    elapsed_s = time.perf_counter() - t0
    print(
        f"Rows written: {len(all_good_rows)}, requests made: {request_count}, took {elapsed_s:.1f} seconds."
    )


@app.command()
def meteo_forecast(
    out: Annotated[
        Path,
        typer.Option(
            help="Path to which the output file is saved. "
            "Adds the forecast creation timestamp to the filename."
        ),
    ],
):
    """Fetch Meteo.lt latest weather forecast and store it to a Parquet file.

    Adds the forecast creation timestamp to the filename.
    """

    all_good_rows = []
    all_quarantined_rows = []
    request_count = 0

    t0 = time.perf_counter()
    out.parent.mkdir(exist_ok=True, parents=True)

    for place in PLACE_CODES:
        good_rows, quarantined_rows = fetch_forecast(place)

        time.sleep(METEO_PAUSE_BETWEEN_REQUESTS)
        request_count += 1

        all_good_rows.extend(good_rows)
        all_quarantined_rows.extend(quarantined_rows)

    if not all_good_rows:
        print(
            f"No valid forecast rows from {len(PLACE_CODES)} places "
            f"({len(all_quarantined_rows)} quarantined), nothing written."
        )
        raise typer.Exit(code=1)

    datetime_mark = datetime.strftime(
        all_good_rows[0]["forecast_created_utc"], "%Y%m%dT%H%M%SZ"
    )

    good_rows_out = out.with_stem(f"{out.stem}_{datetime_mark}")
    all_good_rows_df = pd.DataFrame(all_good_rows)
    all_good_rows_df.to_parquet(good_rows_out, index=False)

    elapsed_s = time.perf_counter() - t0
    print(
        f"Wrote {len(all_good_rows_df)} rows to: {good_rows_out}, took {elapsed_s:.1f} seconds and {request_count} requests."
    )

    quarantine_out = out.with_stem(f"{out.stem}_{datetime_mark}_quarantine")
    if len(all_quarantined_rows) > 0:
        all_quarantined_rows_df = pd.DataFrame(all_quarantined_rows)
        all_quarantined_rows_df.to_parquet(quarantine_out, index=False)
        print(f"Quarantined {len(all_quarantined_rows_df)} rows to {quarantine_out}")
    else:
        quarantine_out.unlink(
            missing_ok=True
        )  # remove a stale file from an earlier run
        print("No rows quarantined")


@app.command()
def entsoe_load(
    start: Annotated[
        date,
        typer.Option(help="Start date (Vilnius Local Time) of the requested period."),
    ],
    end: Annotated[
        date,
        typer.Option(
            help="End date (end date inclusive, Vilnius Local Time) of the requested period."
        ),
    ],
    out: Annotated[Path, typer.Option(help="Path to which the output file is saved.")],
):
    """Fetch ENTSO-E Lithuania electricity grid load for a date range and store to a Parquet file."""
    try:
        days = dates_in_period(start, end)
    except ValueError as exc:
        raise typer.BadParameter(message=str(exc))

    out.parent.mkdir(exist_ok=True, parents=True)

    all_good_rows = []
    all_quarantined_rows = []
    for day in days:
        good_rows, quarantined_rows = ingest_load_day(day=day)
        all_good_rows.extend(good_rows)
        all_quarantined_rows.extend(quarantined_rows)
        print(
            f"ENTSO-E load for {day}: {len(good_rows)} rows returned, {len(quarantined_rows)} rows quarantined"
        )

    all_good_rows_df = pd.DataFrame(all_good_rows)
    all_good_rows_df.to_parquet(out, index=False)
    print(f"Wrote {len(all_good_rows_df)} rows to: {out}")

    quarantine_out = out.with_stem(f"{out.stem}_quarantine")
    if len(all_quarantined_rows) > 0:
        all_quarantined_rows_df = pd.DataFrame(all_quarantined_rows)
        all_quarantined_rows_df.to_parquet(quarantine_out, index=False)
        print(f"Quarantined {len(all_quarantined_rows_df)} rows to: {quarantine_out}")
    else:
        quarantine_out.unlink(
            missing_ok=True
        )  # remove a stale file from an earlier run
        print("No rows quarantined")


@app.command()
def entsoe_generation(
    start: Annotated[
        date,
        typer.Option(help="Start date (Vilnius Local Time) of the requested period."),
    ],
    end: Annotated[
        date,
        typer.Option(
            help="End date (end date inclusive, Vilnius Local Time) of the requested period."
        ),
    ],
    out: Annotated[Path, typer.Option(help="Path to which the output file is saved.")],
):
    """Fetch ENTSO-E Lithuania electricity grid generation for a date range and store to a Parquet file."""
    try:
        days = dates_in_period(start, end)
    except ValueError as exc:
        raise typer.BadParameter(message=str(exc))

    out.parent.mkdir(exist_ok=True, parents=True)

    all_good_rows = []
    all_quarantined_rows = []
    for day in days:
        good_rows, quarantined_rows = ingest_generation_day(day=day)
        all_good_rows.extend(good_rows)
        all_quarantined_rows.extend(quarantined_rows)
        print(
            f"ENTSO-E generation for {day}: {len(good_rows)} rows returned, {len(quarantined_rows)} rows quarantined"
        )

    all_good_rows_df = pd.DataFrame(all_good_rows)
    all_good_rows_df.to_parquet(out, index=False)
    print(f"Wrote {len(all_good_rows_df)} rows to: {out}")

    quarantine_out = out.with_stem(f"{out.stem}_quarantine")
    if len(all_quarantined_rows) > 0:
        all_quarantined_rows_df = pd.DataFrame(all_quarantined_rows)
        all_quarantined_rows_df.to_parquet(quarantine_out, index=False)
        print(f"Quarantined {len(all_quarantined_rows_df)} rows to: {quarantine_out}")
    else:
        quarantine_out.unlink(
            missing_ok=True
        )  # remove a stale file from an earlier run
        print("No rows quarantined")


@app.command()
def entsoe_flows(
    start: Annotated[
        date,
        typer.Option(help="Start date (Vilnius Local Time) of the requested period."),
    ],
    end: Annotated[
        date,
        typer.Option(
            help="End date (end date inclusive, Vilnius Local Time) of the requested period."
        ),
    ],
    out: Annotated[Path, typer.Option(help="Path to which the output file is saved.")],
):
    """Fetch ENTSO-E Lithuania electricity grid cross-border flows for a date range and store to a Parquet file."""
    try:
        days = dates_in_period(start, end)
    except ValueError as exc:
        raise typer.BadParameter(message=str(exc))

    out.parent.mkdir(exist_ok=True, parents=True)

    all_good_rows = []
    all_quarantined_rows = []
    for day in days:
        good_rows, quarantined_rows = ingest_flows_day(day=day)
        all_good_rows.extend(good_rows)
        all_quarantined_rows.extend(quarantined_rows)
        print(
            f"ENTSO-E flows for {day}: {len(good_rows)} rows returned, {len(quarantined_rows)} rows quarantined"
        )

    all_good_rows_df = pd.DataFrame(all_good_rows)
    all_good_rows_df.to_parquet(out, index=False)
    print(f"Wrote {len(all_good_rows_df)} rows to: {out}")

    quarantine_out = out.with_stem(f"{out.stem}_quarantine")
    if len(all_quarantined_rows) > 0:
        all_quarantined_rows_df = pd.DataFrame(all_quarantined_rows)
        all_quarantined_rows_df.to_parquet(quarantine_out, index=False)
        print(f"Quarantined {len(all_quarantined_rows_df)} rows to: {quarantine_out}")
    else:
        quarantine_out.unlink(
            missing_ok=True
        )  # remove a stale file from an earlier run
        print("No rows quarantined")


@app.callback()
def callback():
    """LT Grid Pulse: ingest Lithuanian grid, price and weather data."""
    pass
