"""Pydantic models for incidents, Hindsight retain/recall, and API responses."""

from typing import Any, Literal
from pydantic import BaseModel, Field

OutcomeType = Literal["Resolved", "Failed", "False positive"]
SeverityType = Literal["low", "medium", "high", "critical"]


class IncidentRecord(BaseModel):
    """A security incident record stored in dataset or retained into Hindsight."""

    incident_id: str = Field(min_length=1, max_length=64)
    timestamp: str = Field(min_length=1)
    title: str = Field(min_length=1, max_length=200)
    service: str = Field(min_length=1, max_length=100)
    severity: SeverityType
    alert_text: str = Field(min_length=1, max_length=4000)
    root_cause: str = Field(min_length=1, max_length=2000)
    action_taken: str = Field(min_length=1, max_length=2000)
    outcome: OutcomeType
    outcome_notes: str = Field(min_length=1, max_length=2000)


class RetainIncidentRequest(BaseModel):
    """Request payload to retain a single incident into Hindsight."""

    incident: IncidentRecord
    bank_id: str | None = None
    allow_update: bool = False


class RetainIncidentResponse(BaseModel):
    """Response after retaining an incident into Hindsight."""

    status: Literal["retained", "skipped_duplicate"]
    bank_id: str
    document_id: str
    items_count: int = 0


class SeedResponse(BaseModel):
    """Response summarizing idempotent seeding of synthetic incidents."""

    bank_id: str
    total_in_dataset: int
    retained_count: int
    skipped_count: int
    retained_ids: list[str]
    skipped_ids: list[str]


class RecallRequest(BaseModel):
    """Request payload to recall similar incidents from Hindsight."""

    query: str = Field(min_length=1, max_length=4000)
    bank_id: str | None = None
    max_tokens: int = Field(default=2048, ge=128, le=8192)
    budget: Literal["low", "mid", "high"] = "mid"


class RecalledMemory(BaseModel):
    """Normalized recalled memory item from Hindsight."""

    id: str
    text: str
    type: str | None = None
    document_id: str | None = None
    context: str | None = None
    tags: list[str] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)
    occurred_start: str | None = None
    occurred_end: str | None = None


class RecallQueryResponse(BaseModel):
    """Response returning recalled memories from Hindsight."""

    bank_id: str
    query: str
    count: int
    results: list[RecalledMemory]


class HealthResponse(BaseModel):
    """Health check response showing backend and Hindsight status."""

    status: Literal["ok", "degraded"]
    hindsight_base_url: str
    hindsight_bank_id: str
    hindsight_connected: bool
    hindsight_version: str | None = None
    hindsight_error: str | None = None


class GroupedIncident(BaseModel):
    """Recalled memories grouped by incident_id with cause, actions taken, and outcome."""

    incident_id: str
    title: str | None = None
    service: str | None = None
    severity: str | None = None
    cause: str
    actions_taken: str
    outcome: str
    relevance_rank: int
    memory_count: int
    memory_snippets: list[str] = Field(default_factory=list)


class TriageRequest(BaseModel):
    """Request payload for Stage 2 incident triage."""

    alert_text: str = Field(min_length=1, max_length=4000)
    use_memory: bool = True
    bank_id: str | None = None


class TriageCompareRequest(BaseModel):
    """Request payload to run both memory-off and memory-on triage for one alert."""

    alert_text: str = Field(min_length=1, max_length=4000)
    bank_id: str | None = None


class TriageRecommendation(BaseModel):
    """Structured triage recommendation with validated incident citations."""

    summary: str
    recommended_actions: list[str] = Field(default_factory=list)
    avoid_actions: list[str] = Field(default_factory=list)
    cited_incident_ids: list[str] = Field(default_factory=list)
    rejected_incident_ids: list[str] = Field(default_factory=list)
    reasoning: str


class FailedBeforeWarning(BaseModel):
    """Deterministic warning built in code from relevant Failed past incidents."""

    incident_id: str
    service: str | None = None
    failed_action: str
    cause: str
    warning_message: str


class TriageResponse(BaseModel):
    """Response for a single triage run (with or without Hindsight memory)."""

    use_memory: bool
    alert_text: str
    bank_id: str | None = None
    model: str
    recalled_incidents: list[GroupedIncident] = Field(default_factory=list)
    failed_before_warnings: list[FailedBeforeWarning] = Field(default_factory=list)
    recommendation: TriageRecommendation


class TriageCompareResponse(BaseModel):
    """Side-by-side comparison of memory-off vs memory-on triage for one alert."""

    alert_text: str
    without_memory: TriageResponse
    with_memory: TriageResponse


class FeedbackRequest(BaseModel):
    """Request payload to record an applied fix and outcome into Hindsight."""

    alert_text: str = Field(min_length=1, max_length=4000)
    action_taken: str = Field(min_length=1, max_length=2000)
    outcome: OutcomeType
    title: str | None = Field(default=None, max_length=200)
    service: str | None = Field(default=None, max_length=100)
    severity: SeverityType = "high"
    root_cause: str | None = Field(default=None, max_length=2000)
    outcome_notes: str | None = Field(default=None, max_length=2000)
    incident_id: str | None = Field(default=None, max_length=64)
    bank_id: str | None = None
    timestamp: str | None = None


class FeedbackResponse(BaseModel):
    """Response after recording triage feedback into Hindsight."""

    status: Literal["retained", "skipped_duplicate"]
    bank_id: str
    incident_id: str
    outcome: OutcomeType
    action_taken: str
    items_count: int = 0
