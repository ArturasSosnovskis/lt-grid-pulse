import pytest
from lt_grid_pulse.ingest.meteo import (
    check_stations_exist,
    cut_local_day,
    validate_forecast_rows,
    STATION_CODES,
)
from datetime import datetime, timedelta, date, timezone

FAKE_STATIONS = [{"code": v} for v in STATION_CODES]


def test_check_stations_exist():
    check_stations_exist(wanted_codes=STATION_CODES, stations=FAKE_STATIONS)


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


FORECAST_CREATED_UTC = datetime(2026, 12, 2, 17, 17, 34, tzinfo=timezone.utc)
FAKE_FORECAST_ROWS = [
    {"forecastTimeUtc": "2026-12-02 17:00:00", "airTemperature": -0.9},
    {"forecastTimeUtc": "2026-12-02 18:00:00", "airTemperature": None},
    {"forecastTimeUtc": "2026-12-02 19:00:00", "airTemperature": "x"},
]


def test_validate_forecast_rows_adds_place_and_creation_time():
    good, quarantined = validate_forecast_rows(
        place_code="vilnius",
        created_utc=FORECAST_CREATED_UTC,
        raw_rows=FAKE_FORECAST_ROWS[:2],
    )

    assert len(good) == 2
    assert quarantined == []
    assert good[0]["place_code"] == "vilnius"
    assert good[0]["forecast_created_utc"] == FORECAST_CREATED_UTC
    assert good[0]["ts_utc"] == datetime(2026, 12, 2, 17, 0, tzinfo=timezone.utc)
    assert good[1]["airTemperature"] is None  # null kept, not quarantined


def test_validate_forecast_rows_quarantines_bad_row():
    good, quarantined = validate_forecast_rows(
        place_code="kaunas",
        created_utc=FORECAST_CREATED_UTC,
        raw_rows=FAKE_FORECAST_ROWS,
    )

    assert len(good) == 2
    assert len(quarantined) == 1
    assert quarantined[0].day == date(2026, 12, 2)
    assert quarantined[0].reason.startswith("kaunas | airTemperature")
