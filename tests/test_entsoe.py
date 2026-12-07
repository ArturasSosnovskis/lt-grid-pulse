import pytest
from datetime import datetime, timezone
from pathlib import Path
from lt_grid_pulse.ingest.entsoe import parse_entsoe_load_xml

xml_fixture = (
    Path(__file__).parent / "fixtures" / "entsoe_load_2026-11-17.xml"
).read_bytes()


def test_parse_entsoe_load_xml(xml_input=xml_fixture):
    output = parse_entsoe_load_xml(xml=xml_input)
    assert len(output) == 96
    assert output[0]["ts_utc"] == datetime(2026, 11, 16, 22, 0, tzinfo=timezone.utc)
    assert output[0]["load_mw"] == 1404.77437
    assert output[-1]["ts_utc"] == datetime(2026, 11, 17, 21, 45, tzinfo=timezone.utc)
    assert output[-1]["load_mw"] == 1409.18325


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
    output = parse_entsoe_load_xml(xml)
    assert [row["load_mw"] for row in output] == [1000.0, 1000.0, 1100.0, 1100.0]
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
    output = parse_entsoe_load_xml(xml)
    assert len(output) == 4
    assert output[2] == {
        "ts_utc": datetime(2026, 11, 16, 22, 30, tzinfo=timezone.utc),
        "load_mw": 2000.0,
    }


def test_missing_position_1_raises():
    xml = make_xml([("2026-11-16T22:00Z", "2026-11-16T23:00Z", [(2, 1000)])])
    with pytest.raises(ValueError, match="position 1"):
        parse_entsoe_load_xml(xml)


def test_period_not_whole_number_of_steps_raises():
    xml = make_xml([("2026-11-16T22:00Z", "2026-11-16T22:20Z", [(1, 1000)])])
    with pytest.raises(ValueError, match="not a multiple"):
        parse_entsoe_load_xml(xml)
