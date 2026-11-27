from pydantic import BaseModel, Field, ConfigDict, field_validator, AwareDatetime
from dataclasses import dataclass
from datetime import date, datetime, timezone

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

    observationTimeUtc: AwareDatetime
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
            value_dt = datetime.fromisoformat(value)
            if value_dt.tzinfo is not None:
                return value_dt.astimezone(timezone.utc)
            return value_dt.replace(tzinfo=timezone.utc)
        else:
            return value
