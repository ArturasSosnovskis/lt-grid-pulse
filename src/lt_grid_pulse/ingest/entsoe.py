from lxml import etree
from datetime import datetime, timedelta
from lt_grid_pulse.utils.timez import parse_iso_assume_utc

ENTSOE_RESOLUTIONS = {
    "PT15M": 15,
    "PT30M": 30,
    "PT60M": 60,
}


def parse_entsoe_load_xml(xml: bytes) -> list[dict[str, datetime | float]]:
    """Parse ENTSO-E received xml batch.

    Takes input as xml bytes, returns output rows as a list of dicts (utc timestamp, and float as MW values).
    """

    root = etree.fromstring(xml)
    ns = {"gl": root.nsmap.get(None)}

    periods = root.findall(".//gl:Period", ns)

    output = []

    for period in periods:
        start_text = period.find("gl:timeInterval/gl:start", ns).text
        start_utc = parse_iso_assume_utc(start_text)
        resolution = period.find("gl:resolution", ns).text
        resolution_m = ENTSOE_RESOLUTIONS[resolution]
        points = period.findall("gl:Point", ns)

        for point in points:
            position = int(point.find("gl:position", ns).text)
            ts_utc = start_utc + timedelta(minutes=resolution_m * (position - 1))
            quantity = float(point.find("gl:quantity", ns).text)
            output.append({"ts_utc": ts_utc, "load_mw": quantity})
    return output
