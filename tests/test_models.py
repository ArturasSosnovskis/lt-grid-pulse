import pytest
from datetime import datetime, timezone
from pydantic import ValidationError
from lt_grid_pulse.ingest.models import EleringRawRow, MeteoRawRow


# ELERING MODEL TESTS
@pytest.mark.parametrize(
    "row",
    [
        # price checks
        {"timestamp": 1794866400, "price": None},
        {"timestamp": 1794866400, "price": "72.4"},
        {"timestamp": 1794866400, "price": 99999},
        {"timestamp": 1794866400, "price": -500.01},
        {"timestamp": 1794866400, "price": 4000.01},
        # timestamp checks
        {"price": 72.4},
        {"timestamp": "1794866400", "price": 72.4},
        {"timestamp": -1, "price": 72.4},
        {"timestamp": None, "price": None},
    ],
)
def test_elering_input_model_fails_on_invalid_rows(row):
    with pytest.raises(ValidationError):
        EleringRawRow.model_validate(row)


@pytest.mark.parametrize(
    "row, expected_result",
    [
        # price checks
        ({"timestamp": 1794866400, "price": 72.4}, 72.4),
        ({"timestamp": 1794866400, "price": -12.5}, -12.5),
        ({"timestamp": 1794866400, "price": 80}, 80.0),
        ({"timestamp": 1794866400, "price": 4000}, 4000.0),
        ({"timestamp": 1794866400, "price": -500}, -500.0),
        ({"timestamp": 1794866400, "price": 0.0}, 0.0),
    ],
)
def test_elering_input_model_accepts_valid_price_in_rows(row, expected_result):
    result = EleringRawRow.model_validate(row)
    assert result.price == expected_result
    assert isinstance(result.price, float)


@pytest.mark.parametrize(
    "row, expected_result",
    [
        ({"timestamp": 0, "price": 0.0}, 0),
        ({"timestamp": 1794866400, "price": 0.0}, 1794866400),
    ],
)
def test_elering_input_model_accepts_valid_timestamp_in_rows(row, expected_result):
    result = EleringRawRow.model_validate(row)
    assert result.timestamp == expected_result
    assert isinstance(result.timestamp, int)


@pytest.mark.parametrize(
    "row, expected_result",
    [
        ({"timestamp": 1794866400, "price": 72.4, "extra": 1}, {"timestamp", "price"}),
    ],
)
def test_elering_input_model_ignore_extra_columns(row, expected_result):
    result = EleringRawRow.model_validate(row).model_dump()
    assert result.keys() == expected_result


# METEO MODEL TESTS
REAL_METEO_ROW = {
    "observationTimeUtc": "2026-11-17 00:00:00",
    "airTemperature": 3.6,
    "feelsLikeTemperature": -0.2,
    "windSpeed": 4.7,
    "windGust": 8.3,
    "windDirection": 162,
    "cloudCover": 100,
    "seaLevelPressure": 1001.6,
    "relativeHumidity": 90,
    "precipitation": 0,
    "snowDepth": 0,
    "conditionCode": "cloudy",
}

VALID_METEO_CHANGES = [
    {},
    {"windSpeed": None},  # null reading kept
    {"airTemperature": 7},  # int where a float is expected → 7.0
    {"airTemperature": 60},  # upper bound, inclusive
    {"windDirection": 360},  # upper bound, inclusive
    {"relativeHumidity": 100},  # 100 % is real (fog)
    {"observationTimeUtc": "2026-11-17 00:00:00+02:00"},  # aware string → converted
]


@pytest.mark.parametrize(
    "change",
    VALID_METEO_CHANGES,
    ids=[
        "real_row",
        "null_windspeed",
        "air_int_as_float",
        "air_upper_bound",
        "wind_dir_upper_bound",
        "rel_humid_upper_bound",
        "dt_utc_aware_string",
    ],
)
def test_meteo_input_model_valid_cases(change):
    row = {**REAL_METEO_ROW, **change}
    MeteoRawRow.model_validate(row)


INVALID_METEO_CHANGES = [
    ({"airTemperature": "7.9"}, "airTemperature"),
    ({"airTemperature": 60.1}, "airTemperature"),
    ({"cloudCover": -1}, "cloudCover"),
    ({"observationTimeUtc": "yesterday"}, "observationTimeUtc"),
    ({"observationTimeUtc": None}, "observationTimeUtc"),
]


@pytest.mark.parametrize("change, field", INVALID_METEO_CHANGES)
def test_meteo_input_model_invalid_cases(change, field):
    with pytest.raises(ValidationError, match=field):
        MeteoRawRow.model_validate({**REAL_METEO_ROW, **change})


REAL_METEO_ROW_WO_TS = REAL_METEO_ROW.copy()
REAL_METEO_ROW_WO_TS.pop("observationTimeUtc", None)


def test_meteo_input_model_ts_missing():
    with pytest.raises(ValidationError, match="observationTimeUtc"):
        MeteoRawRow.model_validate(REAL_METEO_ROW_WO_TS)


VALID_METEO_TS_CHANGES = [
    ({}, datetime(2026, 11, 17, 0, 0, tzinfo=timezone.utc)),
    (
        {"observationTimeUtc": "2026-11-17 00:00:00+02:00"},
        datetime(2026, 11, 16, 22, 0, tzinfo=timezone.utc),
    ),
]


@pytest.mark.parametrize("change, expected_time", VALID_METEO_TS_CHANGES)
def test_meteo_input_model_ts_validity(change, expected_time):
    ts = MeteoRawRow.model_validate({**REAL_METEO_ROW, **change}).observationTimeUtc

    assert expected_time == ts
    assert expected_time.tzinfo == ts.tzinfo


EXTRA_METEO_KEYS = [
    (
        {**REAL_METEO_ROW, "foo": 1},
        set(REAL_METEO_ROW)
    ),
]


@pytest.mark.parametrize("row, expected_columns", EXTRA_METEO_KEYS)
def test_meteo_input_model_ignore_extra_columns(row, expected_columns):
    columns = MeteoRawRow.model_validate(row).model_dump().keys()
    assert expected_columns == columns
