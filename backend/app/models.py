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
