import pytest
from datetime import datetime, timezone, timedelta, date
from pathlib import Path
from lt_grid_pulse.ingest.entsoe import (
    parse_entsoe_xml,
    validate_load_rows,
    validate_generation_rows,
    validate_flow_rows,
    prepare_load_params,
    prepare_generation_params,
    prepare_flows_params,
    get_entsoe_token,
    ENTSOE_TOKEN_VAR_NAME,
    ENTSOE_LT_ZONE,
    ENTSOE_LV_ZONE,
    ENTSOE_SE4_ZONE,
    ENTSOE_FLOW_DIRECTIONS,
)
from lt_grid_pulse.utils.timez import local_day_bounds_utc

xml_fixture = (
    Path(__file__).parent / "fixtures" / "entsoe_load_2026-11-17.xml"
).read_bytes()


def test_parse_entsoe_xml(xml_input=xml_fixture):
    output = parse_entsoe_xml(xml=xml_input)
    assert len(output) == 96
    assert output[0]["ts_utc"] == datetime(2026, 11, 16, 22, 0, tzinfo=timezone.utc)
    assert output[0]["quantity_mw"] == 1404.77437
    assert output[-1]["ts_utc"] == datetime(2026, 11, 17, 21, 45, tzinfo=timezone.utc)
    assert output[-1]["quantity_mw"] == 1409.18325


NS = "urn:iec62325.351:tc57wg16:451-6:generationloaddocument:3:0"


def make_xml(periods: list[tuple[str, str, list[tuple[int, float]]]]) -> bytes:
    """Build a minimal ENTSO-E load document: one TimeSeries, PT15M periods.

    Each period is (start, end, [(position, quantity), ...]), times as '2026-11-16T22:00Z'.
    """
    period_xml = ""
    for start, end, points in periods:
        points_xml = "".join(
            f"<Point><position>{pos}</position><quantity>{qty}</quantity></Point>"
            for pos, qty in points
        )
        period_xml += (
            f"<Period><timeInterval><start>{start}</start><end>{end}</end></timeInterval>"
            f"<resolution>PT15M</resolution>{points_xml}</Period>"
        )
    return (
        f'<?xml version="1.0" encoding="utf-8"?>'
        f'<GL_MarketDocument xmlns="{NS}"><TimeSeries>{period_xml}</TimeSeries></GL_MarketDocument>'
    ).encode()


def test_fills_left_out_positions_in_middle_and_tail():
    xml = make_xml([("2026-11-16T22:00Z", "2026-11-16T23:00Z", [(1, 1000), (3, 1100)])])
    output = parse_entsoe_xml(xml)
    assert [row["quantity_mw"] for row in output] == [1000.0, 1000.0, 1100.0, 1100.0]
    assert [row["ts_utc"].strftime("%H:%M") for row in output] == [
        "22:00",
        "22:15",
        "22:30",
        "22:45",
    ]


def test_rows_from_every_period_are_kept():
    xml = make_xml(
        [
            ("2026-11-16T22:00Z", "2026-11-16T22:30Z", [(1, 1000), (2, 1010)]),
            ("2026-11-16T22:30Z", "2026-11-16T23:00Z", [(1, 2000), (2, 2010)]),
        ]
    )
    output = parse_entsoe_xml(xml)
    assert len(output) == 4
    assert output[2]["ts_utc"] == datetime(2026, 11, 16, 22, 30, tzinfo=timezone.utc)
    assert output[2]["quantity_mw"] == 2000.0


def test_missing_position_1_raises():
    xml = make_xml([("2026-11-16T22:00Z", "2026-11-16T23:00Z", [(2, 1000)])])
    with pytest.raises(ValueError, match="position 1"):
        parse_entsoe_xml(xml)


def test_period_not_whole_number_of_steps_raises():
    xml = make_xml([("2026-11-16T22:00Z", "2026-11-16T22:20Z", [(1, 1000)])])
    with pytest.raises(ValueError, match="not a multiple"):
        parse_entsoe_xml(xml)


def make_rows(start: datetime, count: int) -> list[dict[str, datetime | float]]:
    rows = [
        {"ts_utc": start + timedelta(minutes=15 * i), "load_mw": 1000.0}
        for i in range(0, count)
    ]

    return rows


def day_start(day: date) -> datetime:
    """UTC start of a Vilnius day (22:00 or 21:00 UTC the day before)."""
    return local_day_bounds_utc(day)[0]


@pytest.mark.parametrize(
    "day, count",
    [
        (date(2026, 11, 17), 96),  # normal day
        (date(2026, 10, 25), 100),  # clocks go back: 25 hours
        (date(2026, 3, 29), 92),  # clocks go forward: 23 hours
    ],
)
def test_validate_load_rows_accepts_full_day(day, count):
    good, quarantined = validate_load_rows(day, make_rows(day_start(day), count))
    assert len(good) == count
    assert quarantined == []
    assert good[0] == {"ts_utc": day_start(day), "load_mw": 1000.0}


def test_validate_load_rows_raises_on_incomplete_day():
    day = date(2026, 11, 17)
    with pytest.raises(ValueError, match="expected 96 .* got 95"):
        validate_load_rows(day, make_rows(day_start(day), 95))


def test_validate_load_rows_quarantines_bad_value():
    day = date(2026, 11, 17)
    rows = make_rows(day_start(day), 96)
    rows[40]["load_mw"] = -5.0
    good, quarantined = validate_load_rows(day, rows)
    assert len(good) == 95
    assert len(quarantined) == 1
    assert quarantined[0].day == day
    assert quarantined[0].reason.startswith("load_mw")
    assert '"load_mw": -5.0' in quarantined[0].raw


def test_validate_load_rows_drops_rows_outside_day():
    day = date(2026, 11, 17)
    rows = make_rows(
        day_start(day) - timedelta(minutes=15), 98
    )  # 1 before, 96 inside, 1 after
    good, quarantined = validate_load_rows(day, rows)
    assert len(good) == 96
    assert quarantined == []
    assert good[0]["ts_utc"] == day_start(day)


def make_generation_rows(
    day: date, count: int, psr_type: str, is_consumption: bool
) -> list[dict]:
    """One generation series: `count` 15-minute rows from the start of the local day."""
    return [
        {**row, "psr_type": psr_type, "is_consumption": is_consumption, "quantity_mw": row["load_mw"]}
        for row in make_rows(day_start(day), count)
    ]


def test_validate_generation_rows_accepts_full_day():
    day = date(2026, 11, 17)
    rows = make_generation_rows(day, 96, "B19", False) + make_generation_rows(day, 96, "B16", False)
    good, quarantined = validate_generation_rows(day, rows)
    assert len(good) == 192
    assert quarantined == []


def test_validate_generation_rows_raises_on_short_series():
    day = date(2026, 11, 17)
    rows = make_generation_rows(day, 95, "B19", False) + make_generation_rows(day, 96, "B16", False)
    with pytest.raises(ValueError, match="B19"):
        validate_generation_rows(day, rows)


def test_validate_generation_rows_raises_on_empty_day():
    with pytest.raises(ValueError, match="no rows"):
        validate_generation_rows(date(2026, 11, 17), [])


def test_validate_generation_rows_generation_and_consumption_are_two_series():
    day = date(2026, 11, 17)
    rows = make_generation_rows(day, 96, "B10", False) + make_generation_rows(day, 96, "B10", True)
    good, quarantined = validate_generation_rows(day, rows)
    assert len(good) == 192
    assert quarantined == []


def test_validate_generation_rows_raises_on_duplicate_key():
    day = date(2026, 11, 17)
    rows = make_generation_rows(day, 96, "B19", False)
    rows.append(rows[0])  # same ts, psr_type and is_consumption twice
    with pytest.raises(ValueError, match="duplicate"):
        validate_generation_rows(day, rows)


def make_flow_rows(day: date, count: int, from_zone: str, to_zone: str) -> list[dict]:
    """One flow direction: `count` 15-minute rows from the start of the local day."""
    return [
        {**row, "from_zone": from_zone, "to_zone": to_zone, "flow_mw": row["load_mw"]}
        for row in make_rows(day_start(day), count)
    ]


def make_all_flow_rows(day: date, count: int) -> list[dict]:
    """All 6 directions, `count` rows each."""
    rows = []
    for from_zone, to_zone in ENTSOE_FLOW_DIRECTIONS:
        rows.extend(make_flow_rows(day, count, from_zone, to_zone))
    return rows


def test_validate_flow_rows_accepts_full_day():
    day = date(2026, 11, 17)
    good, quarantined = validate_flow_rows(day, make_all_flow_rows(day, 96))
    assert len(good) == 576
    assert quarantined == []


def test_validate_flow_rows_raises_on_short_direction():
    day = date(2026, 11, 17)
    rows = make_all_flow_rows(day, 96)
    rows.pop()  # last direction now has 95 rows
    with pytest.raises(ValueError, match="expected 96 rows, got 95"):
        validate_flow_rows(day, rows)


def test_validate_flow_rows_raises_on_missing_direction():
    day = date(2026, 11, 17)
    rows = [
        row
        for row in make_all_flow_rows(day, 96)
        if not (row["from_zone"] == ENTSOE_LT_ZONE and row["to_zone"] == ENTSOE_SE4_ZONE)
    ]  # LT -> SE4 left out
    with pytest.raises(ValueError, match="missing"):
        validate_flow_rows(day, rows)


def test_validate_flow_rows_raises_on_duplicate_key():
    day = date(2026, 11, 17)
    rows = make_all_flow_rows(day, 96)
    rows.append(rows[0])  # same ts, from_zone and to_zone twice
    with pytest.raises(ValueError, match="duplicate"):
        validate_flow_rows(day, rows)


@pytest.mark.parametrize(
    "day, expected_start_str, expected_end_str",
    [
        (date(2026, 11, 17), "202611162200", "202611172200"),
        (date(2026, 10, 25), "202610242100", "202610252200"),
        (date(2026, 3, 29), "202603282200", "202603292100"),
    ],
)
def test_prepare_load_params_accepts_valid_input(
    day, expected_start_str, expected_end_str
):
    params = prepare_load_params(day)
    assert params["periodStart"] == expected_start_str
    assert params["periodEnd"] == expected_end_str
    assert "securityToken" not in params
    assert params["documentType"] == "A65"
    assert params["processType"] == "A16"
    assert params["outBiddingZone_Domain"] == "10YLT-1001A0008Q"


@pytest.mark.parametrize(
    "day, expected_start_str, expected_end_str",
    [
        (date(2026, 11, 17), "202611162200", "202611172200"),
        (date(2026, 10, 25), "202610242100", "202610252200"),
        (date(2026, 3, 29), "202603282200", "202603292100"),
    ],
)
def test_prepare_generation_params_accepts_valid_input(
    day, expected_start_str, expected_end_str
):
    params = prepare_generation_params(day)
    assert params["periodStart"] == expected_start_str
    assert params["periodEnd"] == expected_end_str
    assert "securityToken" not in params
    assert params["documentType"] == "A75"
    assert params["processType"] == "A16"
    assert params["in_Domain"] == '10YLT-1001A0008Q'


@pytest.mark.parametrize(
    "day, expected_start_str, expected_end_str, flow_direction",
    [
        (date(2026, 11, 17), "202611162200", "202611172200",(ENTSOE_LT_ZONE, ENTSOE_LV_ZONE)),
    ],
)
def test_prepare_flows_params_accepts_valid_input(
    day, expected_start_str, expected_end_str, flow_direction
):
    params = prepare_flows_params(day, flow_direction)
    assert params["periodStart"] == expected_start_str
    assert params["periodEnd"] == expected_end_str
    assert "securityToken" not in params
    assert params["documentType"] == "A11"
    assert params["out_Domain"] == '10YLT-1001A0008Q'
    assert params["in_Domain"] == '10YLV-1001A00074'


def test_get_entsoe_token_returns_value(monkeypatch):
    monkeypatch.setenv(ENTSOE_TOKEN_VAR_NAME, "test-token")
    assert get_entsoe_token() == "test-token"


def test_get_entsoe_token_fails_if_missing(monkeypatch):
    monkeypatch.delenv(ENTSOE_TOKEN_VAR_NAME, raising=False)
    with pytest.raises(ValueError, match=ENTSOE_TOKEN_VAR_NAME):
        get_entsoe_token()


def test_get_entsoe_token_fails_if_empty(monkeypatch):
    monkeypatch.setenv(ENTSOE_TOKEN_VAR_NAME, "")
    with pytest.raises(ValueError, match=ENTSOE_TOKEN_VAR_NAME):
        get_entsoe_token()


def test_validate_load_rows_raises_on_duplicate_timestamps():
    day = date(2026, 11, 17)
    rows = make_rows(day_start(day), 96)
    rows[50]["ts_utc"] = rows[49][
        "ts_utc"
    ]  # still 96 rows, but one slot twice and one missing
    with pytest.raises(ValueError, match="1 duplicate"):
        validate_load_rows(day, rows)
