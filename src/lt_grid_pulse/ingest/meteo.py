import json
from datetime import date, datetime
from pydantic import ValidationError
from lt_grid_pulse.utils.api_call_retry import get_with_retry
from lt_grid_pulse.ingest.models import QuarantinedRow, MeteoRawRow, MeteoForecastRow
from lt_grid_pulse.utils.timez import (
    local_day_bounds_utc,
    dates_in_period,
    parse_iso_assume_utc,
    intervals_in_local_day,
)

STATION_CODES = [
    "vilniaus-ams",
    "kauno-ams",
    "klaipedos-ams",
    "siauliu-ams",
    "panevezio-ams",
]

PLACE_CODES = ["vilnius", "kaunas", "klaipeda", "siauliai", "panevezys"]

BASE_URL = "https://api.meteo.lt/v1"
STATION_LIST_URL = BASE_URL + "/stations"
FORECAST_BASE_URL = BASE_URL + "/places"


def fetch_meteo_api_get_stations() -> list[dict]:
    """Fetch all available stations from meteo.lt"""
    r = get_with_retry(STATION_LIST_URL)
    stations = r.json()
    return stations


def check_stations_exist(wanted_codes: list[str], stations: list[dict]) -> None:
    """Check if all required stations are returned. Raise ValueError with missing codes."""
    available_codes = {station["code"] for station in stations}
    missing_codes = set(wanted_codes) - available_codes
    if missing_codes:
        raise ValueError(f"Station codes missing: {', '.join(sorted(missing_codes))}")


def fetch_meteo_data_per_station(station_code: str, date_utc: date) -> list[dict]:
    """Fetch meteo observation data for one station for one UTC date."""
    observation_url = f"{STATION_LIST_URL}/{station_code}/observations/{date_utc}"
    return get_with_retry(observation_url).json()["observations"]


def fetch_meteo_data_per_station_latest_24h(station_code: str) -> list[dict]:
    """Fetch meteo observation data for one station for last 24 hours (rolling period)."""
    observation_latest_date_url = (
        f"{STATION_LIST_URL}/{station_code}/observations/latest"
    )
    return get_with_retry(observation_latest_date_url).json()["observations"]


def validate_observation_rows(
    station_code: str, day: date, raw_rows: list[dict]
) -> tuple[list[dict], list[QuarantinedRow]]:
    """Validate rows against the MeteoRawRow model, returns good_rows, quarantined_rows.

    No filtering or counting done."""
    taken_in = []
    quarantined = []

    for row in raw_rows:
        try:

            checked = MeteoRawRow.model_validate(row)
            good_row = {
                "station_code": station_code,
                **checked.model_dump(by_alias=True),
            }
            taken_in.append(good_row)

        except ValidationError as exc:
            quarantined.append(
                QuarantinedRow(
                    day=day,
                    raw=json.dumps(row),
                    reason=f"{station_code} | "
                    + "; ".join(
                        f"{err['loc'][0]}: {err['msg']}" for err in exc.errors()
                    ),
                )
            )
    return taken_in, quarantined


def cut_local_day(
    station_code: str, local_day: date, raw_rows: list[dict]
) -> tuple[list[dict], list[QuarantinedRow]]:
    """Return the Meteo measurements in UTC for a given local_day.

    Filter by local_day's start/end_datetimes converted to UTC.
    Rows outside the window are dropped.
    Quarantined: rows with missing or unparsable timestamps, in-period rows that failed model validation.
    Print a warning if the returned + quarantined row counts are not as expected.

    Return (good_rows, quarantined_rows).
    """
    start_dt, end_dt = local_day_bounds_utc(local_day)

    quarantined_bad_ts = []

    filtered_in_period_windows = []

    for row in raw_rows:
        try:
            ts = parse_iso_assume_utc(row["observationTimeUtc"])
        except (KeyError, TypeError, ValueError):
            quarantined_bad_ts.append(
                QuarantinedRow(
                    day=local_day,
                    raw=json.dumps(row),
                    reason=f"{station_code} | observationTimeUtc: missing or not a time.",
                )
            )
            continue
        if not start_dt <= ts < end_dt:
            continue
        filtered_in_period_windows.append(row)

    taken_in, quarantined_by_validation = validate_observation_rows(
        station_code=station_code, day=local_day, raw_rows=filtered_in_period_windows
    )
    quarantined = quarantined_bad_ts + quarantined_by_validation
    taken_row_cnt = len(taken_in)
    quarantined_row_cnt = len(quarantined)
    overall_row_cnt = taken_row_cnt + quarantined_row_cnt
    expected_count = intervals_in_local_day(local_day, minutes=60)
    if expected_count != overall_row_cnt:
        print(
            f"Warning: {station_code}: for {local_day} expected {expected_count} row counts, got {overall_row_cnt}."
        )
    return taken_in, quarantined


def latest_24h_data(station_code: str) -> tuple[list[dict], list[QuarantinedRow]]:
    """Return  Meteo measurements in UTC for latest 24h.

    Quarantined: rows with missing or unparsable timestamps, rows that failed model validation.

    Return (taken_in, quarantined_rows).
    """
    rows = fetch_meteo_data_per_station_latest_24h(station_code=station_code)
    return validate_observation_rows(
        station_code=station_code, day=date.today(), raw_rows=rows
    )


def validate_forecast_rows(
    place_code: str, created_utc: datetime, raw_rows: list[dict]
) -> tuple[list[dict], list[QuarantinedRow]]:
    """Validate forecast rows against the MeteoForecastRow model.

    Good rows get place_code and forecast_created_utc added.
    Quarantined: rows that failed model validation (day = UTC date of the forecast creation).

    Return (taken_in, quarantined_rows).
    """
    taken_in = []
    quarantined = []

    for row in raw_rows:
        try:
            checked = MeteoForecastRow.model_validate(row)
            good_row = {
                "place_code": place_code,
                "forecast_created_utc": created_utc,
                **checked.model_dump(by_alias=True),
            }
            taken_in.append(good_row)
        except ValidationError as exc:
            quarantined.append(
                QuarantinedRow(
                    day=created_utc.date(),
                    raw=json.dumps(row),
                    reason=f"{place_code} | "
                    + "; ".join(
                        f"{err['loc'][0]}: {err['msg']}" for err in exc.errors()
                    ),
                )
            )
    return taken_in, quarantined


def fetch_forecast(place_code: str) -> tuple[list[dict], list[QuarantinedRow]]:
    """Fetch the latest long-term forecast for one place and validate its rows.

    One request; ~85 future timestamps, all stamped with the forecast's creation time (UTC).

    Return (taken_in, quarantined_rows).
    """
    url = f"{FORECAST_BASE_URL}/{place_code}/forecasts/long-term"

    data = get_with_retry(url=url).json()
    created_utc = parse_iso_assume_utc(data["forecastCreationTimeUtc"])
    forecasts = data["forecastTimestamps"]
    taken_in, quarantined = validate_forecast_rows(
        place_code=place_code, created_utc=created_utc, raw_rows=forecasts
    )
    return taken_in, quarantined
