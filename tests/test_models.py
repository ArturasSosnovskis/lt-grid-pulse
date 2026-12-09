import pytest
from datetime import datetime, timezone
from pydantic import ValidationError
from lt_grid_pulse.ingest.models import (
    EleringRawRow,
    MeteoRawRow,
    MeteoForecastRow,
    EntsoeLoadRow,
    EntsoeGenerationRow,
    EntsoeFlowRow,
)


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
    ({**REAL_METEO_ROW, "foo": 1}, set(REAL_METEO_ROW)),
]


@pytest.mark.parametrize("row, expected_columns", EXTRA_METEO_KEYS)
def test_meteo_input_model_ignore_extra_columns(row, expected_columns):
    columns = MeteoRawRow.model_validate(row).model_dump().keys()
    assert expected_columns == columns


# METEO FORECAST MODEL TESTS
REAL_FORECAST_ROW = {
    "forecastTimeUtc": "2026-12-02 17:00:00",
    "airTemperature": -0.9,
    "feelsLikeTemperature": -4.6,
    "windSpeed": 3,
    "windGust": 6,
    "windDirection": 206,
    "cloudCover": 100,
    "seaLevelPressure": 1029,
    "relativeHumidity": 83,
    "totalPrecipitation": 0,
    "conditionCode": "cloudy",
}

VALID_FORECAST_CHANGES = [
    {},
    {"windGust": None},  # null kept
    {"airTemperature": 7},  # int where a float is expected → 7.0
    {"cloudCover": 100},  # upper bound, inclusive
    {"totalPrecipitation": 0.0},  # lower bound, inclusive
]


@pytest.mark.parametrize(
    "change",
    VALID_FORECAST_CHANGES,
    ids=["real_row", "null_gust", "air_int_as_float", "cloud_upper", "precip_zero"],
)
def test_forecast_model_valid_cases(change):
    MeteoForecastRow.model_validate({**REAL_FORECAST_ROW, **change})


INVALID_FORECAST_CHANGES = [
    ({"airTemperature": "7.9"}, "airTemperature"),
    ({"cloudCover": 101}, "cloudCover"),
    ({"totalPrecipitation": -0.1}, "totalPrecipitation"),
    ({"forecastTimeUtc": "tomorrow"}, "forecastTimeUtc"),
    ({"forecastTimeUtc": None}, "forecastTimeUtc"),
]


@pytest.mark.parametrize("change, field", INVALID_FORECAST_CHANGES)
def test_forecast_model_invalid_cases(change, field):
    with pytest.raises(ValidationError, match=field):
        MeteoForecastRow.model_validate({**REAL_FORECAST_ROW, **change})


def test_forecast_model_dump_renames_ts_and_ignores_extra_keys():
    dumped = MeteoForecastRow.model_validate(
        {**REAL_FORECAST_ROW, "foo": 1}
    ).model_dump(by_alias=True)

    assert dumped["ts_utc"] == datetime(2026, 12, 2, 17, 0, tzinfo=timezone.utc)
    assert "forecastTimeUtc" not in dumped
    assert "foo" not in dumped


# ENTSO-E MODEL TESTS
TS = datetime(2026, 11, 16, 22, 0, tzinfo=timezone.utc)

ENTSOE_LOAD_VALID_ROWS = [
    # (row, expected load_mw)
    (
        {"ts_utc": TS, "load_mw": 1404.77437},
        1404.77437,
    ),  # a real value from the fixture
    ({"ts_utc": TS, "load_mw": 0.0}, 0.0),  # lower bound, included
    ({"ts_utc": TS, "load_mw": 5000.0}, 5000.0),  # upper bound, included
    ({"ts_utc": TS, "load_mw": 1400}, 1400.0),  # int is accepted and becomes float
]


@pytest.mark.parametrize("parsed_row, expected_result", ENTSOE_LOAD_VALID_ROWS)
def test_entsoe_load_model_accepts_valid_rows(parsed_row, expected_result):
    row = EntsoeLoadRow.model_validate(parsed_row)
    assert row.ts_utc == TS
    assert row.load_mw == expected_result
    assert isinstance(row.load_mw, float)


ENTSOE_LOAD_INVALID_ROWS = [
    # load_mw checks
    {"ts_utc": TS, "load_mw": -0.1},  # just below the lower bound
    {"ts_utc": TS, "load_mw": 5000.1},  # just above the upper bound
    {"ts_utc": TS, "load_mw": None},  # missing value
    {"ts_utc": TS, "load_mw": "1404.77"},  # string: strict mode rejects it
    {"ts_utc": TS},  # field absent
    # ts_utc checks
    {"ts_utc": datetime(2026, 11, 16, 22, 0), "load_mw": 1404.77},  # naive datetime
    {"ts_utc": "2026-11-16T22:00Z", "load_mw": 1404.77},  # string: strict, no converter
    {"load_mw": 1404.77},  # field absent
]


@pytest.mark.parametrize("invalid_row", ENTSOE_LOAD_INVALID_ROWS)
def test_entsoe_load_model_rejects_invalid_rows(invalid_row):
    with pytest.raises(ValidationError):
        EntsoeLoadRow.model_validate(invalid_row)


ENTSOE_GENERATION_VALID_ROW = {
    "ts_utc": TS,
    "psr_type": "B19",
    "quantity_mw": 1404.77437,
    "is_consumption": True,
}

ENTSOE_GENERATION_VALID_CHANGES = [
    {},  # real row
    {"quantity_mw": 0.0},  # quantity_mw lower bound
    {"quantity_mw": 5000.0},  # quantity_mw upper bound
    {"quantity_mw": 5000},  # quantity_mw int input
    {"is_consumption": False},  # is_consumption bool False input
]


@pytest.mark.parametrize("change", ENTSOE_GENERATION_VALID_CHANGES)
def test_entsoe_generation_model_accepts_valid_rows(change):
    row = {**ENTSOE_GENERATION_VALID_ROW, **change}
    EntsoeGenerationRow.model_validate(row)


ENTSOE_GENERATION_INVALID_CHANGES = [
    {"ts_utc": datetime(2026, 11, 16, 22, 0)},  # naive datetime
    {"ts_utc": "2026-11-16T22:00Z"},  # string: strict, no converter
    {"quantity_mw": -0.1},  # just below the lower bound
    {"quantity_mw": 5000.1},  # just above the upper bound
    {"quantity_mw": "1404.77"},  # string: strict mode rejects it
    {"psr_type": None},  # None value rejected
    {"psr_type": 19},  # int instead of str value
    {"is_consumption": "True"},  # strict mode: str for is_consumption rejected
]


@pytest.mark.parametrize("changes", ENTSOE_GENERATION_INVALID_CHANGES)
def test_entsoe_generation_model_rejects_invalid_rows(changes):
    with pytest.raises(ValidationError):
        EntsoeGenerationRow.model_validate({**ENTSOE_GENERATION_VALID_ROW, **changes})


ENTSOE_FLOW_VALID_ROW = {
    "ts_utc": TS,
    "from_zone": "10YLT-1001A0008Q",  # LT
    "to_zone": "10YLV-1001A00074",  # LV
    "flow_mw": 0.0,  # real value: LT -> LV was 0 MW all day on 17 Nov
}

ENTSOE_FLOW_VALID_CHANGES = [
    {},  # real row
    {"flow_mw": 5000.0},  # upper bound, included
    {"flow_mw": 700},  # int input accepted
    {
        "from_zone": "10YLV-1001A00074",
        "to_zone": "10YLT-1001A0008Q",
    },  # the other direction
]


@pytest.mark.parametrize("change", ENTSOE_FLOW_VALID_CHANGES)
def test_entsoe_flow_model_accepts_valid_rows(change):
    row = {**ENTSOE_FLOW_VALID_ROW, **change}
    EntsoeFlowRow.model_validate(row)


ENTSOE_FLOW_INVALID_CHANGES = [
    {"ts_utc": datetime(2026, 11, 16, 22, 0)},  # naive datetime
    {"ts_utc": "2026-11-16T22:00Z"},  # string: strict, no converter
    {"flow_mw": 5000.1},  # above upper bound, rejected
    {"flow_mw": -0.1},  # below lower bound, rejected
    {"flow_mw": "205.4"},  # str input, rejected by strict model setting
    {"from_zone": None},  # None for one of the codes
    {"to_zone": None},  # None for one of the codes
]


@pytest.mark.parametrize("change", ENTSOE_FLOW_INVALID_CHANGES)
def test_entsoe_flow_model_rejects_invalid_rows(change):
    with pytest.raises(ValidationError):
        EntsoeFlowRow.model_validate({**ENTSOE_FLOW_VALID_ROW, **change})
