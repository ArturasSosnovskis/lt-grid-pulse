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
