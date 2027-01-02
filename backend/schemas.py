"""JSON contracts shared by FastAPI and the persistence boundary."""

from datetime import date
from typing import Generic, TypeVar
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, JsonValue, field_validator, model_validator

from src.models.colab_bundle import Explanation, Scores

Status = Literal["DRIFT", "NO_DRIFT", "PARTIAL", "INSUFFICIENT_EVIDENCE"]
Level = Literal["NORMAL", "INFO", "WARNING", "CRITICAL", "RECOVERY", "INSUFFICIENT_EVIDENCE"]
Scenario = Literal["normal", "gradual", "sudden", "concept", "recovery"]


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)


class Observation(Contract):
    dteday: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    hr: int = Field(ge=0, le=23)
    temp: float | None
    atemp: float | None
    hum: float | None
    windspeed: float | None
    season: int
    weathersit: int
    workingday: int
    prediction: float
    cnt: int | None = Field(default=None, ge=0)

    @field_validator("dteday")
    @classmethod
    def calendar_date(cls, value: str) -> str:
        date.fromisoformat(value)
        return value


class Request(Contract):
    scenario: Scenario | None = None
    window: int = Field(default=1, ge=1, le=12)
    batch: list[Observation] | None = Field(default=None, max_length=200)
    stream: str = Field(default="default", pattern=r"^[A-Za-z0-9_-]{1,48}$")
    labeled_mode: bool = False

    @model_validator(mode="after")
    def check_source(self):
        if (self.batch is None) == (self.scenario is None):
            raise ValueError("Provide either scenario or batch")
        if self.batch is not None:
            if self.window != 1:
                raise ValueError("Window selection is for scenario replay only")
            if self.labeled_mode and any(r.cnt is None for r in self.batch):
                raise ValueError("Labeled batches require cnt")
            times = [(r.dteday, r.hr) for r in self.batch]
            if times != sorted(set(times)):
                raise ValueError("Provide strictly increasing timestamps")
        return self


class Health(Contract):
    model_config = ConfigDict(protected_namespaces=("model_validate", "model_dump"))
    status: Literal["ok", "degraded"]
    model_a: bool
    model_b: bool
    dataset: bool
    auth_enabled: bool
    webhook_enabled: bool = False


class Readiness(Contract):
    status: Literal["ready", "not_ready"]
    database: bool
    artifacts: bool


class BenchmarkResult(Contract):
    reference: int = Field(gt=0)
    rows: int = Field(gt=0)
    status: Status
    tested: int = Field(ge=0)
    flags: list[str]
    missing_upper_left: float = Field(ge=0, le=1)
    duplicates: int = Field(ge=0)
    scored: int = Field(ge=0)
    anomalies: int = Field(ge=0)
    anomaly_rate: float = Field(ge=0, le=1)


class DigitsBenchmark(Contract):
    random_half: BenchmarkResult
    single: BenchmarkResult
    multi: BenchmarkResult
    missing: BenchmarkResult
    small: BenchmarkResult


T = TypeVar("T")


class Page(Contract, Generic[T]):
    items: list[T]
    total: int
    limit: int
    offset: int


class Model(Contract):
    name: Literal["model_a", "model_b"]
    status: Literal["available", "missing", "incomplete"]
    experimental: bool
    metadata: dict[str, JsonValue]


class BenchmarkModel(Contract):
    name: str
    validation: Scores
    test: Scores | None


class ColabComparison(Contract):
    status: Literal["VERIFIED", "UNAVAILABLE", "INVALID"]
    shadow_only: Literal[True]
    baseline: BenchmarkModel | None
    candidates: list[BenchmarkModel]
    winner: str | None
    device: Literal["cuda", "cpu"] | None
    shap_comparison: Explanation | None


class Risk(Contract):
    status: Literal["AVAILABLE", "UNLABELED", "UNAVAILABLE", "INSUFFICIENT_EVIDENCE", "UNAVAILABLE_CUSTOM_BATCH", "UNAVAILABLE_CUSTOM_PAIR"]
    experimental: Literal[True] = True
    labeled_mode: bool
    probability: float | None = Field(default=None, ge=0, le=1)
    attributions: dict[str, float] = Field(default_factory=dict)
    disclaimer: str = "Experimental replay model. Independent production failure logs are required."


class Latest(Risk):
    run_id: int


class Decision(Contract):
    level: Level
    reasons: list[str]
    confirmed: list[str]
    risk: float | None


class Run(Contract):
    source_type: Literal["custom_pair", "model_stream"] | None = None
    model_b_status: Literal["UNAVAILABLE_CUSTOM_BATCH", "UNAVAILABLE_CUSTOM_PAIR"] | None = None
    id: int
    created_at: str
    source: str
    window: int
    end: str | None
    rows: int
    labeled_mode: bool
    status: Status
    metrics: dict[str, float | None]
    risk: Risk
    decision: Decision


class LivePoint(Contract):
    run_id: int
    source: str
    window: int
    created_at: str
    status: Status
    max_psi: float | None
    prediction_psi: float | None
    drifting_feature_share: float | None
    anomaly_rate: float | None
    level: Level
    reasons: list[str]
    resolved_at: str | None


class StreamSnapshot(Contract):
    dataset: str
    model: str
    reference_sha256: str
    evaluation_sha256: str
    latest: Run


class Feature(Contract):
    name: str
    status: Status
    test: Literal["ks", "chi_square"]
    reference_n: int
    current_n: int
    reference_mean: float | None
    reference_std: float | None
    current_mean: float | None
    current_std: float | None
    statistic: float | None
    p_value: float | None
    q_value: float | None
    psi: float | None
    js: float | None
    wasserstein: float | None
    severity: str | None
    drift: bool | None
    sparse_expected: bool | None = None


class Delivery(Contract):
    run_id: int
    alert_state: Literal["WARNING", "CRITICAL"]
    status: Literal["PENDING", "DELIVERED", "EXHAUSTED"]
    attempts: int
    max_attempts: int
    last_status_code: int | None
    last_error: str | None
    next_retry_at: str | None
    updated_at: str


class Alert(Decision):
    id: int
    run_id: int
    created_at: str
    source: str
    resolved_at: str | None
