"""FastAPI entrypoint for Déjà Vu backend (Stage 1: Hindsight retain, recall, and seeding)."""

from fastapi import Depends, FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware

from app.agent import AgentServiceError, TriageAgentService
from app.config import Settings, get_settings
from app.memory import HindsightMemoryService, MemoryServiceError, load_incidents_dataset
from app.models import (
    FeedbackRequest,
    FeedbackResponse,
    HealthResponse,
    IncidentRecord,
    RecallQueryResponse,
    RecallRequest,
    RetainIncidentRequest,
    RetainIncidentResponse,
    SeedResponse,
    TriageCompareRequest,
    TriageCompareResponse,
    TriageRequest,
    TriageResponse,
)

app = FastAPI(
    title="Déjà Vu API",
    description="Security incident response agent with Hindsight memory.",
    version="0.1.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


def get_memory_service(settings: Settings = Depends(get_settings)) -> HindsightMemoryService:
    """Dependency providing HindsightMemoryService."""
    return HindsightMemoryService(settings=settings)


def get_triage_agent(
    settings: Settings = Depends(get_settings),
    memory_service: HindsightMemoryService = Depends(get_memory_service),
) -> TriageAgentService:
    """Dependency providing TriageAgentService."""
    return TriageAgentService(settings=settings, memory_service=memory_service)


@app.get("/health", response_model=HealthResponse)
async def health(
    settings: Settings = Depends(get_settings),
    memory_service: HindsightMemoryService = Depends(get_memory_service),
) -> HealthResponse:
    """Report API and Hindsight server connectivity status."""
    connected, version, error = await memory_service.check_health()
    return HealthResponse(
        status="ok" if connected else "degraded",
        hindsight_base_url=settings.hindsight_base_url,
        hindsight_bank_id=settings.hindsight_bank_id,
        hindsight_connected=connected,
        hindsight_version=version,
        hindsight_error=error,
    )


@app.get("/api/incidents", response_model=list[IncidentRecord])
async def list_seed_incidents(settings: Settings = Depends(get_settings)) -> list[IncidentRecord]:
    """Return the 18 synthetic incidents from data/incidents.json."""
    try:
        return load_incidents_dataset(settings.incidents_data_path)
    except (FileNotFoundError, ValueError) as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.post("/api/memory/seed", response_model=SeedResponse)
async def seed_memory(
    bank_id: str | None = None,
    settings: Settings = Depends(get_settings),
    memory_service: HindsightMemoryService = Depends(get_memory_service),
) -> SeedResponse:
    """Seed the 18 synthetic incidents into Hindsight without duplicates."""
    try:
        incidents = load_incidents_dataset(settings.incidents_data_path)
        return await memory_service.seed_incidents(incidents=incidents, bank_id=bank_id)
    except MemoryServiceError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    except (FileNotFoundError, ValueError) as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.post("/api/memory/retain", response_model=RetainIncidentResponse)
async def retain_incident(
    payload: RetainIncidentRequest,
    memory_service: HindsightMemoryService = Depends(get_memory_service),
) -> RetainIncidentResponse:
    """Retain a single incident into Hindsight (duplicate-safe by default)."""
    try:
        return await memory_service.retain_incident(
            incident=payload.incident,
            bank_id=payload.bank_id,
            allow_update=payload.allow_update,
        )
    except MemoryServiceError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@app.post("/api/memory/recall", response_model=RecallQueryResponse)
async def recall_incidents(
    payload: RecallRequest,
    memory_service: HindsightMemoryService = Depends(get_memory_service),
) -> RecallQueryResponse:
    """Recall similar past incidents from Hindsight."""
    try:
        return await memory_service.recall_incidents(
            query=payload.query,
            bank_id=payload.bank_id,
            max_tokens=payload.max_tokens,
            budget=payload.budget,
        )
    except MemoryServiceError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@app.post("/api/triage", response_model=TriageResponse)
async def triage_alert(
    payload: TriageRequest,
    agent: TriageAgentService = Depends(get_triage_agent),
) -> TriageResponse:
    """Triage an incoming security alert with or without Hindsight memory."""
    try:
        return await agent.triage(
            alert_text=payload.alert_text,
            use_memory=payload.use_memory,
            bank_id=payload.bank_id,
        )
    except (MemoryServiceError, AgentServiceError) as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@app.post("/api/feedback", response_model=FeedbackResponse)
async def record_feedback(
    payload: FeedbackRequest,
    memory_service: HindsightMemoryService = Depends(get_memory_service),
) -> FeedbackResponse:
    """Record an applied fix and outcome (Resolved, Failed, False positive) into Hindsight."""
    try:
        return await memory_service.record_feedback(payload)
    except MemoryServiceError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@app.post("/api/triage/compare", response_model=TriageCompareResponse)
async def compare_triage(
    payload: TriageCompareRequest,
    agent: TriageAgentService = Depends(get_triage_agent),
) -> TriageCompareResponse:
    """Compare memory-off vs memory-on triage for the same security alert."""
    try:
        return await agent.compare(
            alert_text=payload.alert_text,
            bank_id=payload.bank_id,
        )
    except (MemoryServiceError, AgentServiceError) as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@app.post("/api/feedback", response_model=FeedbackResponse)
async def record_feedback(
    payload: FeedbackRequest,
    memory_service: HindsightMemoryService = Depends(get_memory_service),
) -> FeedbackResponse:
    """Record an applied fix and outcome (Resolved, Failed, False positive) into Hindsight."""
    try:
        return await memory_service.record_feedback(payload)
    except MemoryServiceError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
