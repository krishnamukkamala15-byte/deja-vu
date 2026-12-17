"""Hindsight memory service wrapper for retain, recall, and duplicate-safe seeding."""

import json
from pathlib import Path
from typing import Any

from hindsight_client import Hindsight

from app.config import Settings
from app.models import (
    IncidentRecord,
    RecallQueryResponse,
    RecalledMemory,
    RetainIncidentResponse,
    SeedResponse,
)

BANK_MISSION = (
    "Track security incident alerts, root causes, attempted remediations, "
    "and whether each remediation Resolved the incident, Failed, or was a False positive "
    "so on-call engineers avoid repeating past mistakes."
)


class MemoryServiceError(RuntimeError):
    """Raised when Hindsight cannot be reached or returns an error."""


def load_incidents_dataset(path: Path) -> list[IncidentRecord]:
    """Load and validate synthetic incidents from JSON, rejecting duplicate IDs."""
    if not path.exists():
        raise FileNotFoundError(f"Incidents dataset not found at {path}")

    raw = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw, list):
        raise ValueError("Incidents dataset must be a JSON array")

    incidents: list[IncidentRecord] = []
    seen_ids: set[str] = set()
    for item in raw:
        record = IncidentRecord.model_validate(item)
        if record.incident_id in seen_ids:
            raise ValueError(f"Duplicate incident_id in dataset: {record.incident_id}")
        seen_ids.add(record.incident_id)
        incidents.append(record)

    return incidents


def format_incident_for_hindsight(incident: IncidentRecord) -> str:
    """Format an incident record into structured text optimized for Hindsight extraction."""
    return (
        f"Incident {incident.incident_id}: {incident.title}\n"
        f"Service: {incident.service} | Severity: {incident.severity} | Outcome: {incident.outcome}\n"
        f"Alert: {incident.alert_text}\n"
        f"Root Cause: {incident.root_cause}\n"
        f"Action Taken: {incident.action_taken}\n"
        f"Outcome Notes: {incident.outcome_notes}"
    )


def build_incident_metadata(incident: IncidentRecord) -> dict[str, str]:
    """Build string-valued metadata dictionary required by Hindsight retain."""
    return {
        "incident_id": incident.incident_id,
        "service": incident.service,
        "severity": incident.severity,
        "outcome": incident.outcome,
        "title": incident.title,
        "action_taken": incident.action_taken,
    }


def build_incident_tags(incident: IncidentRecord) -> list[str]:
    """Build structured tags for outcome, severity, and service filtering."""
    outcome_slug = incident.outcome.lower().replace(" ", "_")
    return [
        f"incident:{incident.incident_id}",
        f"outcome:{outcome_slug}",
        f"severity:{incident.severity}",
        f"service:{incident.service}",
    ]


class HindsightMemoryService:
    """Async service managing Hindsight bank setup, retain, recall, and seeding."""

    def __init__(self, settings: Settings, client: Any | None = None) -> None:
        self.settings = settings
        self._client = client

    def _get_client(self) -> Any:
        if self._client is None:
            api_key = self.settings.hindsight_api_key or None
            self._client = Hindsight(
                base_url=self.settings.hindsight_base_url,
                api_key=api_key,
            )
        return self._client

    def resolve_bank_id(self, bank_id: str | None = None) -> str:
        """Return explicit bank_id or default configured bank."""
        return bank_id or self.settings.hindsight_bank_id

    async def check_health(self) -> tuple[bool, str | None, str | None]:
        """Verify live connectivity to Hindsight server."""
        try:
            client = self._get_client()
            version_resp = await client.aget_version()
            version = getattr(version_resp, "api_version", None) or getattr(version_resp, "version", None)
            if version is None:
                version = str(version_resp)
            return True, version, None
        except Exception as exc:
            return False, None, f"{type(exc).__name__}: {exc}"

    async def ensure_bank(self, bank_id: str | None = None) -> str:
        """Create or update the Hindsight memory bank profile."""
        target_bank = self.resolve_bank_id(bank_id)
        try:
            client = self._get_client()
            await client.acreate_bank(
                bank_id=target_bank,
                name="Déjà Vu On-Call Security Memory",
                mission=BANK_MISSION,
                retain_mission=(
                    "Extract security alert symptoms, affected services, root causes, "
                    "exact remediation steps tried, and whether each fix Resolved, Failed, or was a False positive."
                ),
            )
            return target_bank
        except Exception as exc:
            raise MemoryServiceError(
                f"Failed to initialize Hindsight bank '{target_bank}' at {self.settings.hindsight_base_url}: {exc}"
            ) from exc

    async def list_existing_document_ids(self, bank_id: str | None = None) -> set[str]:
        """List all existing document_ids in a bank to prevent duplicate retention."""
        target_bank = self.resolve_bank_id(bank_id)
        client = self._get_client()
        existing: set[str] = set()
        offset = 0
        limit = 100

        try:
            while True:
                resp = await client.alist_documents(bank_id=target_bank, limit=limit, offset=offset)
                items = getattr(resp, "items", None) or []
                for item in items:
                    doc_id = getattr(item, "id", None)
                    if doc_id:
                        existing.add(doc_id)
                if len(items) < limit:
                    break
                offset += limit
            return existing
        except Exception as exc:
            raise MemoryServiceError(
                f"Failed to list Hindsight documents in bank '{target_bank}': {exc}"
            ) from exc

    async def retain_incident(
        self,
        incident: IncidentRecord,
        bank_id: str | None = None,
        allow_update: bool = False,
        existing_ids: set[str] | None = None,
    ) -> RetainIncidentResponse:
        """Retain an incident into Hindsight, skipping duplicates unless allow_update is True."""
        target_bank = await self.ensure_bank(bank_id)
        known_ids = existing_ids if existing_ids is not None else await self.list_existing_document_ids(target_bank)

        if not allow_update and incident.incident_id in known_ids:
            return RetainIncidentResponse(
                status="skipped_duplicate",
                bank_id=target_bank,
                document_id=incident.incident_id,
                items_count=0,
            )

        try:
            client = self._get_client()
            resp = await client.aretain(
                bank_id=target_bank,
                content=format_incident_for_hindsight(incident),
                timestamp=incident.timestamp,
                context=f"security_incident:{incident.service}:{incident.outcome}",
                document_id=incident.incident_id,
                metadata=build_incident_metadata(incident),
                tags=build_incident_tags(incident),
                update_mode="replace",
            )
            items_count = getattr(resp, "items_count", 1) or 1
            return RetainIncidentResponse(
                status="retained",
                bank_id=target_bank,
                document_id=incident.incident_id,
                items_count=items_count,
            )
        except Exception as exc:
            raise MemoryServiceError(
                f"Failed to retain incident '{incident.incident_id}' into Hindsight: {exc}"
            ) from exc

    async def seed_incidents(
        self,
        incidents: list[IncidentRecord],
        bank_id: str | None = None,
    ) -> SeedResponse:
        """Idempotently seed synthetic incidents into Hindsight without duplicates."""
        target_bank = await self.ensure_bank(bank_id)
        existing_ids = await self.list_existing_document_ids(target_bank)

        retained_ids: list[str] = []
        skipped_ids: list[str] = []

        for incident in incidents:
            result = await self.retain_incident(
                incident=incident,
                bank_id=target_bank,
                allow_update=False,
                existing_ids=existing_ids,
            )
            if result.status == "retained":
                retained_ids.append(incident.incident_id)
                existing_ids.add(incident.incident_id)
            else:
                skipped_ids.append(incident.incident_id)

        return SeedResponse(
            bank_id=target_bank,
            total_in_dataset=len(incidents),
            retained_count=len(retained_ids),
            skipped_count=len(skipped_ids),
            retained_ids=retained_ids,
            skipped_ids=skipped_ids,
        )

    async def recall_incidents(
        self,
        query: str,
        bank_id: str | None = None,
        max_tokens: int = 2048,
        budget: str = "mid",
    ) -> RecallQueryResponse:
        """Recall relevant incident memories from Hindsight."""
        target_bank = self.resolve_bank_id(bank_id)
        try:
            client = self._get_client()
            resp = await client.arecall(
                bank_id=target_bank,
                query=query,
                max_tokens=max_tokens,
                budget=budget,
            )
            raw_results = getattr(resp, "results", None) or []
            memories: list[RecalledMemory] = []
            for item in raw_results:
                occurred_start = getattr(item, "occurred_start", None)
                occurred_end = getattr(item, "occurred_end", None)
                memories.append(
                    RecalledMemory(
                        id=str(getattr(item, "id", "")),
                        text=str(getattr(item, "text", "")),
                        type=getattr(item, "type", None),
                        document_id=getattr(item, "document_id", None),
                        context=getattr(item, "context", None),
                        tags=list(getattr(item, "tags", None) or []),
                        metadata=dict(getattr(item, "metadata", None) or {}),
                        occurred_start=str(occurred_start) if occurred_start is not None else None,
                        occurred_end=str(occurred_end) if occurred_end is not None else None,
                    )
                )
            return RecallQueryResponse(
                bank_id=target_bank,
                query=query,
                count=len(memories),
                results=memories,
            )
        except Exception as exc:
            raise MemoryServiceError(
                f"Failed to recall memories from Hindsight bank '{target_bank}': {exc}"
            ) from exc
