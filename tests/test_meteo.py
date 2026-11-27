import pytest
from lt_grid_pulse.ingest.meteo import check_stations_exist, STATION_CODES

FAKE_STATIONS = [{"code": v} for v in STATION_CODES]


def test_check_stations_exist():
    check_stations_exist(wanted_codes=STATION_CODES, stations=FAKE_STATIONS)


WANTED_CODES_ERROR = STATION_CODES | {"none-ams"}


def test_check_stations_exist_raise_error():
    with pytest.raises(ValueError, match="none-ams"):
        check_stations_exist(wanted_codes=WANTED_CODES_ERROR, stations=FAKE_STATIONS)
