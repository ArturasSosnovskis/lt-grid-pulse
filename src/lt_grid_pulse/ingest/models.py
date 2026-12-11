from pydantic import BaseModel, Field, ConfigDict, field_validator, AwareDatetime
from dataclasses import dataclass
from datetime import date
from lt_grid_pulse.utils.timez import parse_iso_assume_utc

# Sanity limits for electricity prices in Lithuania, manual choice.
# Records with prices outside the range go to quarantine.
# Change limits if valid readings end in quarantine.
ELERING_PRICE_LOWER_BOUND = -500
ELERING_PRICE_UPPER_BOUND = 4000
# UNIX time start boundary, to catch negative time values.
ELERING_TS_LOWER_BOUND = 0


class EleringRawRow(BaseModel):
    model_config = ConfigDict(strict=True)

    timestamp: int = Field(ge=ELERING_TS_LOWER_BOUND)
    price: float = Field(ge=ELERING_PRICE_LOWER_BOUND, le=ELERING_PRICE_UPPER_BOUND)


@dataclass
class QuarantinedRow:
    day: date
    raw: str
    reason: str


# Sanity limits for meteorological measurement values in Lithuania, manual choice.
METEO_AIR_TEMPERATURE_LOWER_BOUND = -60
METEO_AIR_TEMPERATURE_UPPER_BOUND = 60
METEO_WIND_SPEED_UPPER_BOUND = 75
METEO_WIND_DIRECTION_UPPER_BOUND = 360
METEO_CLOUD_COVER_UPPER_BOUND = 100
METEO_SEA_LEVEL_PRESSURE_LOWER_BOUND = 900
METEO_SEA_LEVEL_PRESSURE_UPPER_BOUND = 1100
METEO_RELATIVE_HUMIDITY_UPPER_BOUND = 100


class MeteoRawRow(BaseModel):
    model_config = ConfigDict(strict=True)

    observationTimeUtc: AwareDatetime = Field(serialization_alias="ts_utc")
    airTemperature: float | None = Field(
        default=None,
        ge=METEO_AIR_TEMPERATURE_LOWER_BOUND,
        le=METEO_AIR_TEMPERATURE_UPPER_BOUND,
    )
    feelsLikeTemperature: float | None = Field(
        default=None,
        ge=METEO_AIR_TEMPERATURE_LOWER_BOUND,
        le=METEO_AIR_TEMPERATURE_UPPER_BOUND,
    )
    windSpeed: float | None = Field(default=None, ge=0, le=METEO_WIND_SPEED_UPPER_BOUND)
    windGust: float | None = Field(default=None, ge=0, le=METEO_WIND_SPEED_UPPER_BOUND)
    windDirection: int | None = Field(
        default=None, ge=0, le=METEO_WIND_DIRECTION_UPPER_BOUND
    )
    cloudCover: int | None = Field(default=None, ge=0, le=METEO_CLOUD_COVER_UPPER_BOUND)
    seaLevelPressure: float | None = Field(
        default=None,
        ge=METEO_SEA_LEVEL_PRESSURE_LOWER_BOUND,
        le=METEO_SEA_LEVEL_PRESSURE_UPPER_BOUND,
    )
    relativeHumidity: int | None = Field(
        default=None, ge=0, le=METEO_RELATIVE_HUMIDITY_UPPER_BOUND
    )
    precipitation: float | None = Field(default=None, ge=0)
    snowDepth: int | None = Field(default=None, ge=0)
    conditionCode: str | None = Field(default=None)

    @field_validator("observationTimeUtc", mode="before")
    @classmethod
    def parse_utc(cls, value):
        if isinstance(value, str):
            return parse_iso_assume_utc(value)
        else:
            return value


class MeteoForecastRow(BaseModel):
    model_config = ConfigDict(strict=True)

    forecastTimeUtc: AwareDatetime = Field(serialization_alias="ts_utc")
    airTemperature: float | None = Field(
        default=None,
        ge=METEO_AIR_TEMPERATURE_LOWER_BOUND,
        le=METEO_AIR_TEMPERATURE_UPPER_BOUND,
    )
    feelsLikeTemperature: float | None = Field(
        default=None,
        ge=METEO_AIR_TEMPERATURE_LOWER_BOUND,
        le=METEO_AIR_TEMPERATURE_UPPER_BOUND,
    )
    windSpeed: float | None = Field(default=None, ge=0, le=METEO_WIND_SPEED_UPPER_BOUND)
    windGust: float | None = Field(default=None, ge=0, le=METEO_WIND_SPEED_UPPER_BOUND)
    windDirection: int | None = Field(
        default=None, ge=0, le=METEO_WIND_DIRECTION_UPPER_BOUND
    )
    cloudCover: int | None = Field(default=None, ge=0, le=METEO_CLOUD_COVER_UPPER_BOUND)
    seaLevelPressure: float | None = Field(
        default=None,
        ge=METEO_SEA_LEVEL_PRESSURE_LOWER_BOUND,
        le=METEO_SEA_LEVEL_PRESSURE_UPPER_BOUND,
    )
    relativeHumidity: int | None = Field(
        default=None, ge=0, le=METEO_RELATIVE_HUMIDITY_UPPER_BOUND
    )
    totalPrecipitation: float | None = Field(default=None, ge=0)
    conditionCode: str | None = Field(default=None)

    @field_validator("forecastTimeUtc", mode="before")
    @classmethod
    def parse_utc(cls, value):
        if isinstance(value, str):
            return parse_iso_assume_utc(value)
        else:
            return value


# Sanity limits ENTSO-E electrical grid load for Lithuania, manual choice.
ENTSOE_MW_LOWER_BOUND = 0
ENTSOE_MW_UPPER_BOUND = 5000


class EntsoeLoadRow(BaseModel):
    model_config = ConfigDict(strict=True)

    ts_utc: AwareDatetime
    load_mw: float = Field(ge=ENTSOE_MW_LOWER_BOUND, le=ENTSOE_MW_UPPER_BOUND)


class EntsoeGenerationRow(BaseModel):
    model_config = ConfigDict(strict=True)

    ts_utc: AwareDatetime
    psr_type: str
    is_consumption: bool
    quantity_mw: float = Field(ge=ENTSOE_MW_LOWER_BOUND, le=ENTSOE_MW_UPPER_BOUND)


class EntsoeFlowRow(BaseModel):
    model_config = ConfigDict(strict=True)

    ts_utc: AwareDatetime
    from_zone: str
    to_zone: str
    flow_mw: float = Field(ge=ENTSOE_MW_LOWER_BOUND, le=ENTSOE_MW_UPPER_BOUND)
