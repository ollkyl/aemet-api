from datetime import datetime
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from aemet_api.domain.models import Aggregation, WeatherField
from aemet_api.domain.timeutils import localize, to_utc


class WeatherQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")

    start: datetime
    end: datetime  # exclusive, so consecutive ranges never overlap
    station: list[str] = Field(min_length=1)
    aggregation: Aggregation = Aggregation.NONE
    fields: list[WeatherField] = []

    @model_validator(mode="after")
    def normalize(self) -> Self:
        self.start = to_utc(localize(self.start))
        self.end = to_utc(localize(self.end))
        if self.end <= self.start:
            raise ValueError("end must be after start")
        if len(set(self.station)) != len(self.station):
            raise ValueError("station must not repeat")
        self.fields = self.fields or list(WeatherField)
        return self


class DataPoint(BaseModel):
    timestamp: datetime = Field(serialization_alias="datetime")
    temperature: float | None = None
    pressure: float | None = None
    wind_speed: float | None = None


class StationResult(BaseModel):
    station_id: str
    station: str
    data: list[DataPoint]


class WeatherResponse(BaseModel):
    aggregation: Aggregation
    results: list[StationResult]


class StationStatusResult(BaseModel):
    station_id: str
    station: str
    loaded_from: datetime | None
    loaded_until: datetime | None
    loading: bool
