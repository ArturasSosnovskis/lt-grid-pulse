import pytest
from lt_grid_pulse.ingest.meteo import (
    check_stations_exist,
    cut_local_day,
    STATION_CODES,
)
from datetime import datetime, timedelta, date

FAKE_STATIONS = [{"code": v} for v in STATION_CODES]


def test_check_stations_exist():
    check_stations_exist(wanted_codes=set(STATION_CODES), stations=FAKE_STATIONS)


WANTED_CODES_ERROR = STATION_CODES + ["none-ams"]


def test_check_stations_exist_raise_error():
    with pytest.raises(ValueError, match="none-ams"):
        check_stations_exist(wanted_codes=WANTED_CODES_ERROR, stations=FAKE_STATIONS)


def gen_fake_rows(naive_start_dt: datetime) -> list[dict]:
    return [
        {"observationTimeUtc": str(naive_start_dt + timedelta(hours=i))}
        for i in range(48)
    ]


@pytest.mark.parametrize(
    "local_day, naive_start_dt, expected_count",
    [
        (
            date(2026, 11, 17),
            datetime(2026, 11, 16),
            24,
        ),
        (
            date(2026, 10, 25),
            datetime(2026, 10, 24),
            25,
        ),
        (
            date(2026, 3, 29),
            datetime(2026, 3, 28),
            23,
        ),
    ],
    ids=["normal", "autumn", "spring"],
)
def test_cut_local_day_filtering(local_day, naive_start_dt, expected_count):
    good, quarantined = cut_local_day(
        station_code="vilniaus-ams",
        local_day=local_day,
        raw_rows=gen_fake_rows(naive_start_dt),
    )
    assert len(good) == expected_count
    assert len(quarantined) == 0



@pytest.mark.parametrize(
    "local_day, naive_start_dt, expected_count",
    [
        (
            date(2026, 11, 17),
            datetime(2026, 11, 16),
            23,
        )
    ],
)
def test_cut_local_day_hour_missing(local_day, naive_start_dt, expected_count, capsys):
    rows = gen_fake_rows(naive_start_dt)
    del rows[30]
    good, quarantined = cut_local_day(
        station_code="vilniaus-ams", local_day=local_day, raw_rows=rows
    )
    out = capsys.readouterr().out

    assert len(good) == expected_count
    assert len(quarantined) == 0
    assert "Warning" in out



@pytest.mark.parametrize(
    "local_day, naive_start_dt, expected_count",
    [
        (
            date(2026, 11, 17),
            datetime(2026, 11, 16),
            23,
        )
    ],
)
def test_cut_local_day_bad_temperature(
    local_day, naive_start_dt, expected_count, capsys
):
    rows = gen_fake_rows(naive_start_dt)
    rows[30]["airTemperature"] = "x"
    good, quarantined = cut_local_day(
        station_code="vilniaus-ams", local_day=local_day, raw_rows=rows
    )
    out = capsys.readouterr().out

    assert len(good) == expected_count
    assert len(quarantined) == 1
    assert "Warning" not in out
