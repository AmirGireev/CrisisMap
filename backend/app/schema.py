# Gemeinsamer Datenvertrag (HazardModel) für Backend und Frontend, jede Schätzung trägt estimate: true.
import json
import math
from datetime import datetime, timezone
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

MAX_PROPS_CHARS = 2000


# Keine Extra-Felder
class Strict(BaseModel):
    model_config = ConfigDict(extra='forbid')


# Ein Ereignis
class Event(Strict):
    id: str = Field(min_length=1, max_length=200)
    type: Literal['fire', 'earthquake', 'storm', 'flood', 'temperature']
    lat: float = Field(ge=-90, le=90, allow_inf_nan=False)
    lon: float = Field(ge=-180, le=180, allow_inf_nan=False)
    severity: float = Field(ge=0, le=10000, allow_inf_nan=False)
    ts: datetime
    valid_until: datetime
    source: str = Field(min_length=1, max_length=40)
    props: dict = Field(default_factory=dict)
    minor: bool = False

    @field_validator('ts', 'valid_until')
    @classmethod
    def _utc(cls, v):
        # Zeitzone prüfen
        if v.tzinfo is None:
            raise ValueError('Zeit braucht eine Zeitzone (UTC)')
        return v.astimezone(timezone.utc)

    @field_validator('props')
    @classmethod
    def _props(cls, v):
        try:
            text = json.dumps(v, allow_nan=False)
        except (TypeError, ValueError) as e:
            raise ValueError('props muss reines JSON sein') from e
        if len(text) > MAX_PROPS_CHARS:
            raise ValueError('props ist zu lang')
        return v

    @model_validator(mode='after')
    def _order(self):
        if self.valid_until <= self.ts:
            raise ValueError('valid_until muss nach ts liegen')
        return self


# Prognose-Zone
class Zone(Strict):
    cluster: str = Field(max_length=100)
    hours: int = Field(ge=0, le=48)
    band: Literal['core', 'possible']
    geometry: dict
    wind_kmh: float | None = Field(default=None, ge=0, le=400)
    wind_from: float | None = Field(default=None, ge=0, le=360)
    estimate: Literal[True] = True


class ProtectedAlert(Strict):
    cluster: str = Field(max_length=100)
    area_code: str = Field(max_length=40)
    area_name: str = Field(max_length=200)
    hours: int = Field(ge=0, le=48)
    estimate: Literal[True] = True


class Route(Strict):
    state: Literal['ok', 'safe', 'dead_end', 'no_roads', 'unavailable', 'outside', 'no_fire']
    minutes: float | None = Field(default=None, ge=0)
    slack_min: float | None = None
    fire_km: float | None = Field(default=None, ge=0)
    line: dict | None = None
    estimate: Literal[True] = True

    @field_validator('minutes', 'slack_min')
    @classmethod
    def _finite(cls, v):
        if v is not None and not math.isfinite(v):
            raise ValueError('keine endliche Zahl')
        return v


class PlaceWarning(Strict):
    name: str = Field(max_length=200)
    lat: float = Field(ge=-90, le=90)
    lon: float = Field(ge=-180, le=180)
    status_now: Literal['ok', 'tight', 'dead_end', 'unknown']
    by_hour: dict[int, Literal['ok', 'tight', 'dead_end', 'unknown']] = Field(default_factory=dict)
    latest_departure_h: int | None = Field(default=None, ge=0, le=48)
    leave_by: str | None = Field(default=None, max_length=40)
    level: Literal['red', 'orange', 'green', 'unknown'] = 'unknown'
    estimate: Literal[True] = True


class Focus(Strict):
    lat: float = Field(ge=-90, le=90, allow_inf_nan=False)
    lon: float = Field(ge=-180, le=180, allow_inf_nan=False)


class Answer(Strict):
    text: str = Field(max_length=1200)
    source: Literal['ai', 'fallback']
    estimate: Literal[True] = True
    focus: list[Focus] = Field(default_factory=list, max_length=30)


class TestPoint(Strict):
    lat: float = Field(ge=-90, le=90, allow_inf_nan=False)
    lon: float = Field(ge=-180, le=180, allow_inf_nan=False)


# Anfrage an den Assistenten
class SummaryRequest(Strict):
    topic: Literal['overview', 'fires', 'storms', 'floods', 'temperature', 'quakes', 'wind', 'spot']
    lat: float | None = Field(default=None, ge=-90, le=90, allow_inf_nan=False)
    lon: float | None = Field(default=None, ge=-180, le=180, allow_inf_nan=False)
    points: list[TestPoint] = Field(default_factory=list, max_length=5)
    event_id: str | None = Field(default=None, min_length=1, max_length=200)
    test_index: int | None = Field(default=None, ge=0, le=4)

    @model_validator(mode='after')
    def _spot(self):
        if self.test_index is not None and (self.event_id or self.lat is not None or self.test_index >= len(self.points)):
            raise ValueError('Testbrand braucht points und weder Ort noch Ereignis')
        if (self.lat is None) != (self.lon is None):
            raise ValueError('lat und lon nur zusammen')
        if self.event_id and self.lat is not None:
            raise ValueError('Ort oder Ereignis, nicht beides')
        if self.topic == 'spot' and self.lat is None:
            raise ValueError('Thema spot braucht einen Ort')
        return self


class TestFiresRequest(Strict):
    points: list[TestPoint] = Field(min_length=1, max_length=5)


class SimulateRequest(Strict):
    speed_factor: float = Field(ge=0.5, le=3, allow_inf_nan=False)
    turn_deg: float = Field(ge=-180, le=180, allow_inf_nan=False)
    quick: bool = False
    points: list[TestPoint] = Field(default_factory=list, max_length=5)


class EscapeTestRequest(Strict):
    lat: float = Field(ge=-90, le=90, allow_inf_nan=False)
    lon: float = Field(ge=-180, le=180, allow_inf_nan=False)
    points: list[TestPoint] = Field(min_length=1, max_length=5)


# Prüf-Fall mit echter und berechneter Fläche
class ValidationCase(Strict):
    id: str = Field(min_length=1, max_length=60)
    name: str = Field(min_length=1, max_length=120)
    start: datetime
    lat: float = Field(ge=-90, le=90, allow_inf_nan=False)
    lon: float = Field(ge=-180, le=180, allow_inf_nan=False)
    hours: int = Field(ge=1, le=48)
    wind_kmh: float = Field(ge=0, le=300, allow_inf_nan=False)
    wind_from: float = Field(ge=0, le=360, allow_inf_nan=False)
    real_km2: float = Field(ge=0, allow_inf_nan=False)
    estimate_km2: float = Field(ge=0, allow_inf_nan=False)
    covered_pct: float = Field(ge=0, le=100, allow_inf_nan=False)
    unburnt_pct: float = Field(ge=0, le=100, allow_inf_nan=False)
    real: dict
    modeled: dict
    modeled_likely: dict
    source: str = Field(min_length=1, max_length=200)
    estimate: Literal[True] = True


# Durchschnitt über viele echte Brände
class BenchmarkSummary(Strict):
    n: int = Field(ge=1, le=10000)
    wind: str = Field(min_length=1, max_length=40)
    covered_pct: float = Field(ge=0, le=100, allow_inf_nan=False)
    unburnt_pct: float = Field(ge=0, le=100, allow_inf_nan=False)
    iou_pct: float = Field(ge=0, le=100, allow_inf_nan=False)
    estimate: Literal[True] = True


class Validation(Strict):
    available: bool
    cases: list[ValidationCase] = Field(default_factory=list)
    summary: BenchmarkSummary | None = None


# Gesamter Datenvertrag
class HazardModel(Strict):
    events: list[Event] = Field(default_factory=list)
    zones: list[Zone] = Field(default_factory=list)
    protected_alerts: list[ProtectedAlert] = Field(default_factory=list)
    routes: list[Route] = Field(default_factory=list)
    warnings: list[PlaceWarning] = Field(default_factory=list)
