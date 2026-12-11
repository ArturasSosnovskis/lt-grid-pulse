import os
import json
from httpx import HTTPStatusError
from lxml import etree
from datetime import datetime, timedelta, date
from pydantic import ValidationError
from lt_grid_pulse.utils.api_call_retry import get_with_retry
from lt_grid_pulse.utils.timez import (
    parse_iso_assume_utc,
    local_day_bounds_utc,
    intervals_in_local_day,
)
from lt_grid_pulse.ingest.models import (
    EntsoeLoadRow,
    EntsoeGenerationRow,
    EntsoeFlowRow,
    QuarantinedRow,
)

ENTSOE_RESOLUTIONS = {
    "PT15M": 15,
    "PT30M": 30,
    "PT60M": 60,
}


ENTSOE_BASE_URL = "https://web-api.tp.entsoe.eu/api"
ENTSOE_TOKEN_VAR_NAME = "ENTSOE_API_TOKEN"
# A16 = realised load
ENTSOE_PROCESS_TYPE = "A16"
ENTSOE_LT_ZONE = "10YLT-1001A0008Q"
# Timeout: worst case scenarion can take around 20-25s (found out in testing).
ENTSOE_CALL_TIMEOUT_S = 30

# ENTSO-E Load source constants
# A65 = total load
ENTSOE_LOAD_DOCUMENT_TYPE = "A65"

# ENTSO-E Generation source constants
ENTSOE_GENERATION_DOCUMENT_TYPE = "A75"

# ENTSO-E Flows source constants
ENTSOE_FLOWS_DOCUMENT_TYPE = "A11"
# Neighbouring zones (EIC codes) with a physical link to LT.
ENTSOE_LV_ZONE = "10YLV-1001A00074"
ENTSOE_PL_ZONE = "10YPL-AREA-----S"
ENTSOE_SE4_ZONE = "10Y1001A1001A47J"
# One request per direction: (from zone = out_Domain, to zone = in_Domain).
ENTSOE_FLOW_DIRECTIONS = [
    (ENTSOE_LT_ZONE, ENTSOE_LV_ZONE),
    (ENTSOE_LT_ZONE, ENTSOE_PL_ZONE),
    (ENTSOE_LT_ZONE, ENTSOE_SE4_ZONE),
    (ENTSOE_LV_ZONE, ENTSOE_LT_ZONE),
    (ENTSOE_PL_ZONE, ENTSOE_LT_ZONE),
    (ENTSOE_SE4_ZONE, ENTSOE_LT_ZONE),
]


# --- Request: params per dataset, token, fetch ---


def prepare_load_params(day: date) -> dict[str, str]:
    """Query parameters for one Vilnius day of actual LT electricity load (without the token)."""
    period_start, period_end = local_day_bounds_utc(day)

    return {
        "documentType": ENTSOE_LOAD_DOCUMENT_TYPE,
        "processType": ENTSOE_PROCESS_TYPE,
        "outBiddingZone_Domain": ENTSOE_LT_ZONE,
        "periodStart": period_start.strftime("%Y%m%d%H%M"),
        "periodEnd": period_end.strftime("%Y%m%d%H%M"),
    }


def prepare_generation_params(day: date) -> dict[str, str]:
    """Query parameters for one Vilnius day of actual LT electricity generation (without the token)."""
    period_start, period_end = local_day_bounds_utc(day)

    return {
        "documentType": ENTSOE_GENERATION_DOCUMENT_TYPE,
        "processType": ENTSOE_PROCESS_TYPE,
        "in_Domain": ENTSOE_LT_ZONE,
        "periodStart": period_start.strftime("%Y%m%d%H%M"),
        "periodEnd": period_end.strftime("%Y%m%d%H%M"),
    }


def prepare_flows_params(day: date, flow_direction: tuple[str, str]) -> dict[str, str]:
    """Query parameters for one Vilnius day of actual LT cross border electricity flows (without the token)."""
    period_start, period_end = local_day_bounds_utc(day)

    return {
        "documentType": ENTSOE_FLOWS_DOCUMENT_TYPE,
        "out_Domain": flow_direction[0],
        "in_Domain": flow_direction[1],
        "periodStart": period_start.strftime("%Y%m%d%H%M"),
        "periodEnd": period_end.strftime("%Y%m%d%H%M"),
    }


def prepare_entsoe_params(
    day: date, source: str, flow_direction: tuple[str, str] | None = None
) -> dict[str, str]:
    """Collect ENTSO-E params for requested source (and day). No token"""
    if source == "load":
        params = prepare_load_params(day)
    elif source == "generation":
        params = prepare_generation_params(day)
    elif source == "flows":
        if flow_direction is None:
            raise ValueError("flows source requires flow_direction")
        params = prepare_flows_params(day, flow_direction)
    else:
        raise ValueError(f"Unknown source: {source}")

    return params


def get_entsoe_token() -> str:
    """Return the ENTSO-E token from the environment; raise ValueError if missing or empty"""
    token = os.environ.get(ENTSOE_TOKEN_VAR_NAME)
    if not token:
        raise ValueError(f"{ENTSOE_TOKEN_VAR_NAME} is not set or empty")
    return token


def fetch_entsoe_daily_data(day: date, params: dict[str, str]) -> bytes:
    """Return the ENTSO-E XML bytes for one Vilnius day for specified source.

    Raises ValueError if ENTSO-E returns an HTTP error. The message has only the
    status code and the day, not the URL, because the URL contains the token."""
    params_w_token = {**params, "securityToken": get_entsoe_token()}
    try:
        response = get_with_retry(
            url=ENTSOE_BASE_URL, params=params_w_token, timeout=ENTSOE_CALL_TIMEOUT_S
        )
    except HTTPStatusError as exc:
        raise ValueError(
            f"ENTSO-E returned HTTP {exc.response.status_code} for {day}"
        ) from None

    return response.content


# --- Parse: ENTSO-E XML -> generic rows (shared by all datasets) ---


def xml_single_element_to_text(
    el: etree._Element, path: str, ns: dict[str, str]
) -> str | None:
    """Find first child at path and return it's text if available, else return None."""
    element = el.find(path, ns)
    return element.text if element is not None else None


def parse_entsoe_xml(
    xml: bytes,
) -> list[dict[str, datetime | float | str | None]]:
    """Parse ENTSO-E received xml batch.

    Takes input as xml bytes, returns output rows as a list of dicts (utc timestamp, and float as MW values).
    A03: a left-out position repeats the previous value, up to the period end.
    Raises ValueError in two cases:
    1) If the first position row is missing.
    2) The period length is not a whole multiple of the resolution.
    """
    root = etree.fromstring(xml)
    ns = {"gl": root.nsmap.get(None)}

    output = []

    for timeseries in root.findall(".//gl:TimeSeries", ns):

        psr_type = xml_single_element_to_text(
            timeseries, "gl:MktPSRType/gl:psrType", ns
        )

        in_bidding_zone = xml_single_element_to_text(
            timeseries, "gl:inBiddingZone_Domain.mRID", ns
        )
        in_flow = xml_single_element_to_text(timeseries, "gl:in_Domain.mRID", ns)

        in_domain = in_bidding_zone if in_bidding_zone is not None else in_flow

        out_bidding_zone = xml_single_element_to_text(
            timeseries, "gl:outBiddingZone_Domain.mRID", ns
        )
        out_flow = xml_single_element_to_text(timeseries, "gl:out_Domain.mRID", ns)

        out_domain = out_bidding_zone if out_bidding_zone is not None else out_flow

        for period in timeseries.findall("gl:Period", ns):
            start_text = period.find("gl:timeInterval/gl:start", ns).text
            end_text = period.find("gl:timeInterval/gl:end", ns).text
            start_dt_utc = parse_iso_assume_utc(start_text)
            end_dt_utc = parse_iso_assume_utc(end_text)

            resolution = period.find("gl:resolution", ns).text
            resolution_m = ENTSOE_RESOLUTIONS[resolution]

            period_minutes = round((end_dt_utc - start_dt_utc).total_seconds() / 60)
            if period_minutes % resolution_m != 0:
                raise ValueError(
                    f"Period {start_text}-{end_text} is not a multiple of {resolution}"
                )
            n_positions = period_minutes // resolution_m

            sent = {}
            for point in period.findall("gl:Point", ns):
                position = int(point.find("gl:position", ns).text)
                sent[position] = float(point.find("gl:quantity", ns).text)

            if 1 not in sent:
                raise ValueError(
                    f"Period starting {start_text}: position 1 missing, nothing to fill from"
                )

            last_value = None
            for position in range(1, n_positions + 1):
                if position in sent:
                    last_value = sent[position]
                # else: A03 left this position out, so last_value (the previous one) carries forward
                ts_utc = start_dt_utc + timedelta(minutes=resolution_m * (position - 1))
                output.append(
                    {
                        "ts_utc": ts_utc,
                        "psr_type": psr_type,
                        "in_domain": in_domain,
                        "out_domain": out_domain,
                        "quantity_mw": last_value,
                    }
                )
    return output


# --- Align: generic rows -> each dataset's row shape ---


def align_entsoe_load(
    data: list[dict[str, datetime | float | str | None]],
) -> list[dict[str, datetime | float]]:
    """Select only needed attributes of ENTSO-E common output and align naming to fit the ENTSO-E load row model."""

    return [
        {
            "ts_utc": row["ts_utc"],
            "load_mw": row["quantity_mw"],
        }
        for row in data
    ]


def align_entsoe_generation(
    data: list[dict[str, datetime | float | str | None]],
) -> list[dict[str, datetime | str | bool | float]]:
    """Select only needed attributes of ENTSO-E common output and align naming to fit the ENTSO-E generation row model."""

    return [
        {
            "ts_utc": row["ts_utc"],
            "psr_type": row["psr_type"],
            "is_consumption": row["out_domain"] is not None,
            "quantity_mw": row["quantity_mw"],
        }
        for row in data
    ]


def align_entsoe_flows(
    data: list[dict[str, datetime | float | str | None]],
) -> list[dict[str, datetime | float | str]]:
    """Select only needed attributes of ENTSO-E common output and align naming to fit the ENTSO-E flows row model."""

    return [
        {
            "ts_utc": row["ts_utc"],
            "from_zone": row["out_domain"],
            "to_zone": row["in_domain"],
            "flow_mw": row["quantity_mw"],
        }
        for row in data
    ]


# --- Validate: one Vilnius day per dataset ---


def validate_load_rows(
    day: date, data: list[dict[str, datetime | float]]
) -> tuple[list[dict[str, datetime | float]], list[QuarantinedRow]]:
    """Validate ENTSO-E one day's load rows; return (validated, quarantined).

    Rows outside the day are dropped. Bad rows are quarantined.
    Raise ValueError if a timestamp appears more than once, or if good + quarantined
    doesn't match the day's interval count.
    """

    start_dt, end_dt = local_day_bounds_utc(day)
    validated = []
    quarantined = []
    in_window_ts = []

    for row in data:
        if start_dt <= row["ts_utc"] < end_dt:
            in_window_ts.append(row["ts_utc"])
            try:
                validated_row = EntsoeLoadRow.model_validate(row).model_dump()
                validated.append(validated_row)
            except ValidationError as exc:
                quarantined.append(
                    QuarantinedRow(
                        day=day,
                        raw=json.dumps(row, default=str),
                        reason="; ".join(
                            f"{err['loc'][0]}: {err['msg']}" for err in exc.errors()
                        ),
                    )
                )

    duplicate_cnt = len(in_window_ts) - len(set(in_window_ts))
    if duplicate_cnt > 0:
        raise ValueError(
            f"ENTSO-E load data for {day}: {duplicate_cnt} duplicate timestamp(s)."
        )

    validated_row_cnt = len(validated)
    quarantined_row_cnt = len(quarantined)
    overall_row_cnt = validated_row_cnt + quarantined_row_cnt
    intervals_in_local_day_cnt = intervals_in_local_day(day)
    if intervals_in_local_day_cnt != overall_row_cnt:
        raise ValueError(
            f"ENTSO-E load data counts: for {day} expected {intervals_in_local_day_cnt} rows, got {overall_row_cnt}."
        )
    return validated, quarantined


def validate_generation_rows(
    day: date, data: list[dict[str, datetime | str | bool | float]]
) -> tuple[list[dict[str, datetime | str | bool | float]], list[QuarantinedRow]]:
    """Validate ENTSO-E one day's generation rows; return (validated, quarantined).

    Rows outside the day are dropped. Bad rows are quarantined.
    Raise ValueError if a row key ("ts_utc", "psr_type", "is_consumption") appears more than once, or if a series ("psr_type", "is_consumption") count
    doesn't match the day's interval count.
    """
    start_dt, end_dt = local_day_bounds_utc(day)
    validated = []
    quarantined = []
    in_window_keys = set()
    duplicate_keys = []
    series_cnt = {}

    for row in data:
        if start_dt <= row["ts_utc"] < end_dt:
            row_key = (row["ts_utc"], row["psr_type"], row["is_consumption"])
            if row_key in in_window_keys:
                duplicate_keys.append(row_key)
            in_window_keys.add(row_key)
            series = (row["psr_type"], row["is_consumption"])
            series_cnt[series] = series_cnt.get(series, 0) + 1
            try:
                validated_row = EntsoeGenerationRow.model_validate(row).model_dump()
                validated.append(validated_row)
            except ValidationError as exc:
                quarantined.append(
                    QuarantinedRow(
                        day=day,
                        raw=json.dumps(row, default=str),
                        reason="; ".join(
                            f"{err['loc'][0]}: {err['msg']}" for err in exc.errors()
                        ),
                    )
                )

    if len(duplicate_keys) > 0:
        raise ValueError(
            f"ENTSO-E generation data for {day} has duplicate key(s): {duplicate_keys}"
        )

    # Types vary per day, but a published day always has at least one series.
    # ENTSO-E answers "no data" with HTTP 200 and no TimeSeries, so check it here.
    if not series_cnt:
        raise ValueError(
            f"ENTSO-E generation data for {day}: no rows in the day (not published yet?)."
        )

    intervals_in_local_day_cnt = intervals_in_local_day(day)
    for series, count in series_cnt.items():
        if count != intervals_in_local_day_cnt:
            raise ValueError(
                f"ENTSO-E generation data counts: for {day}, {series} expected {intervals_in_local_day_cnt} rows, got {count}."
            )
    return validated, quarantined


def validate_flow_rows(
    day: date, data: list[dict[str, datetime | float | str]]
) -> tuple[list[dict[str, datetime | str | float]], list[QuarantinedRow]]:
    """Validate ENTSO-E one day's flows rows; return (validated, quarantined).

    Rows outside the day are dropped. Bad rows are quarantined.
    Raise ValueError if a row key ("ts_utc", "from_zone", "to_zone") appears more than once, if a series ("from_zone", "to_zone") count
    doesn't match the day's interval count or an expected direction of the series is missing.
    """
    start_dt, end_dt = local_day_bounds_utc(day)
    validated = []
    quarantined = []
    in_window_keys = set()
    duplicate_keys = []
    series_cnt = {}

    for row in data:
        if start_dt <= row["ts_utc"] < end_dt:
            row_key = (row["ts_utc"], row["from_zone"], row["to_zone"])
            if row_key in in_window_keys:
                duplicate_keys.append(row_key)
            in_window_keys.add(row_key)
            series = (row["from_zone"], row["to_zone"])
            series_cnt[series] = series_cnt.get(series, 0) + 1
            try:
                validated_row = EntsoeFlowRow.model_validate(row).model_dump()
                validated.append(validated_row)
            except ValidationError as exc:
                quarantined.append(
                    QuarantinedRow(
                        day=day,
                        raw=json.dumps(row, default=str),
                        reason="; ".join(
                            f"{err['loc'][0]}: {err['msg']}" for err in exc.errors()
                        ),
                    )
                )
    if len(duplicate_keys) > 0:
        raise ValueError(
            f"ENTSO-E flows data for {day} has duplicate key(s): {duplicate_keys}"
        )
    series_set = set(series_cnt.keys())
    if series_set != set(ENTSOE_FLOW_DIRECTIONS):
        missing_directions = [
            direction
            for direction in ENTSOE_FLOW_DIRECTIONS
            if direction not in series_set
        ]
        raise ValueError(
            f"ENTSO-E flow direction/s missing for {day}: {missing_directions}"
        )

    intervals_in_local_day_cnt = intervals_in_local_day(day)
    for series, count in series_cnt.items():
        if count != intervals_in_local_day_cnt:
            raise ValueError(
                f"ENTSO-E flow data counts: for {day}, {series} expected {intervals_in_local_day_cnt} rows, got {count}."
            )
    return validated, quarantined


# --- Day pipelines: params -> fetch -> parse -> align -> validate ---


def ingest_load_day(
    day: date,
) -> tuple[list[dict[str, datetime | float]], list[QuarantinedRow]]:
    """Fetch, parse, remap and validate one Vilnius day of ENTSO-E load; return (good_rows, quarantined_rows)."""
    xml = fetch_entsoe_daily_data(day, params=prepare_entsoe_params(day, "load"))
    rows = parse_entsoe_xml(xml=xml)
    aligned_rows = align_entsoe_load(rows)
    good, quarantined = validate_load_rows(day=day, data=aligned_rows)
    return good, quarantined


def ingest_generation_day(
    day: date,
) -> tuple[list[dict[str, datetime | float | str | bool]], list[QuarantinedRow]]:
    """Fetch, parse, remap and validate one Vilnius day of ENTSO-E generation; return (good_rows, quarantined_rows).

    Ensure order by ts_utc, psr_type, is_consumption."""
    xml = fetch_entsoe_daily_data(
        day,
        params=prepare_entsoe_params(day, "generation"),
    )
    rows = parse_entsoe_xml(xml=xml)
    aligned_rows = align_entsoe_generation(rows)
    good, quarantined = validate_generation_rows(
        day=day,
        data=aligned_rows,
    )
    good_ordered = sorted(
        good, key=lambda row: (row["ts_utc"], row["psr_type"], row["is_consumption"])
    )

    return good_ordered, quarantined


def ingest_flows_day(
    day: date,
) -> tuple[list[dict[str, datetime | str | float]], list[QuarantinedRow]]:
    """Fetch, parse, remap and validate one Vilnius day of ENTSO-E flow; return (good_rows, quarantined_rows).

    Ensure order by ts_utc, from_zone, to_zone."""
    all_rows = []
    for direction in ENTSOE_FLOW_DIRECTIONS:
        try:
            xml = fetch_entsoe_daily_data(
                day,
                params=prepare_entsoe_params(
                    day,
                    "flows",
                    flow_direction=direction,
                ),
            )
        except ValueError as exc:
            raise ValueError(f"{exc}: direction/s: {direction}") from None
        rows = parse_entsoe_xml(xml=xml)
        aligned_rows = align_entsoe_flows(rows)
        all_rows.extend(aligned_rows)
    good, quarantined = validate_flow_rows(
        day=day,
        data=all_rows,
    )

    good_ordered = sorted(
        good, key=lambda row: (row["ts_utc"], row["from_zone"], row["to_zone"])
    )
    return good_ordered, quarantined
