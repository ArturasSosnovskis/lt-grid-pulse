from lt_grid_pulse.utils.api_call_retry import get_with_retry

STATION_CODES = {
    "vilniaus-ams",
    "kauno-ams",
    "klaipedos-ams",
    "siauliu-ams",
    "panevezio-ams",
}

BASE_URL = "https://api.meteo.lt/v1"
STATION_LIST_URL = BASE_URL + "/stations"


def fetch_meteo_api_get_stations() -> list[dict]:
    """Fetch all available stations from meteo.lt"""
    r = get_with_retry(STATION_LIST_URL)
    stations = r.json()
    return stations


def check_stations_exist(wanted_codes: set[str], stations: list[dict]) -> None:
    """Check if all required stations are returned. Raise ValueError with missing codes."""
    available_codes = {station["code"] for station in stations}
    missing_codes = wanted_codes - available_codes
    if missing_codes:
        raise ValueError(f"Station codes missing: {', '.join(sorted(missing_codes))}")
