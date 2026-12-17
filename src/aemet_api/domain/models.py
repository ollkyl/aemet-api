from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum


class Aggregation(StrEnum):
    NONE = "none"
    HOURLY = "hourly"
    DAILY = "daily"
    MONTHLY = "monthly"


class WeatherField(StrEnum):
    TEMPERATURE = "temperature"
    PRESSURE = "pressure"
    WIND_SPEED = "wind_speed"


@dataclass(frozen=True, slots=True)
class Measurement:
    station_id: str
    station_name: str
    timestamp: datetime  # UTC
    temperature: float | None
    pressure: float | None
    wind_speed: float | None


@dataclass(frozen=True, slots=True)
class AggregatedPoint:
    timestamp: datetime  # UTC start of the bucket
    temperature: float | None
    pressure: float | None
    wind_speed: float | None


@dataclass(frozen=True, slots=True)
class StationSeries:
    station_id: str
    station_name: str
    points: list[AggregatedPoint]


@dataclass(frozen=True, slots=True)
class StationStatus:
    station_id: str
    station_name: str
    # UTC, the earliest and the latest stored measurement
    loaded_from: datetime | None
    loaded_until: datetime | None
    loading: bool  # the first download hasn't finished yet
