"""Hindsight memory service wrapper for retain, recall, and duplicate-safe seeding."""

from datetime import datetime, timezone
import json
import re
from pathlib import Path
from typing import Any
from uuid import uuid4

from hindsight_client import Hindsight

from app.config import Settings
from app.models import (
    FeedbackRequest,
    FeedbackResponse,
    GroupedIncident,
    IncidentRecord,
    RecallQueryResponse,
    RecalledMemory,
    RetainIncidentResponse,
    SeedResponse,
)

_INCIDENT_ID_RE = re.compile(r"\b(INC-[A-Z0-9]+(?:-[A-Z0-9]+)*)\b")
_TOKEN_RE = re.compile(r"[a-z0-9][a-z0-9_-]*")
_GENERIC_ALERT_WORDS = {
    "about", "account", "accounts", "activity", "after", "alert", "alerts",
    "also", "and", "anomalous", "attempt", "attempts", "auth", "blocked",
    "check", "client", "clients", "code", "command", "commands", "confirmed",
    "connection", "connections", "could", "critical", "data", "detected",
    "during", "endpoint", "endpoints", "error", "errors", "event", "events",
    "expected", "external", "failed", "failure", "failures", "for", "from",
    "high", "host", "hosts", "inbound", "incident", "incidents", "info",
    "internal", "into", "ip", "ips", "issue", "issues", "large", "last",
    "login", "logins", "logs", "low", "medium", "minute", "minutes", "miss",
    "more", "most", "multiple", "network", "new", "not", "observed", "off",
    "one", "only", "other", "outbound", "over", "port", "possible", "prod",
    "rate", "recent", "repeated", "request", "requests", "root", "server",
    "servers", "service", "services", "session", "sessions", "several",
    "should", "since", "some", "spike", "spikes", "status", "sudden",
    "suspicious", "system", "that", "the", "their", "them", "then", "there",
    "these", "this", "those", "time", "traffic", "two", "unexpected",
    "unknown", "user", "users", "using", "warning", "was", "were", "what",
    "when", "where", "which", "while", "with", "without", "zero",
}
_KNOWN_PORTS_OR_STATUS = {"22", "80", "443", "401", "429", "500", "502", "503", "504", "3306", "3333", "5432", "6379"}
_OUTCOME_BY_TAG = {
    "resolved": "Resolved",
    "failed": "Failed",
    "false_positive": "False positive",
}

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

    async def record_feedback(self, payload: FeedbackRequest) -> FeedbackResponse:
        """Persist an applied fix and its outcome into Hindsight with a unique incident ID."""
        incident_id = (payload.incident_id or "").strip() or f"INC-FB-{uuid4().hex[:8].upper()}"
        timestamp = (payload.timestamp or "").strip() or datetime.now(timezone.utc).isoformat()
        service = (payload.service or "").strip() or "unknown-service"
        title = (payload.title or "").strip() or f"{payload.outcome} Fix on {service}"
        root_cause = (payload.root_cause or "").strip() or "Recorded from on-call triage feedback."
        outcome_notes = (payload.outcome_notes or "").strip() or (
            f"{payload.outcome}: {payload.action_taken}"
        )

        record = IncidentRecord(
            incident_id=incident_id,
            timestamp=timestamp,
            title=title[:200],
            service=service[:100],
            severity=payload.severity,
            alert_text=payload.alert_text,
            root_cause=root_cause,
            action_taken=payload.action_taken,
            outcome=payload.outcome,
            outcome_notes=outcome_notes,
        )
        retain_resp = await self.retain_incident(
            incident=record,
            bank_id=payload.bank_id,
            allow_update=False,
        )
        return FeedbackResponse(
            status=retain_resp.status,
            bank_id=retain_resp.bank_id,
            incident_id=retain_resp.document_id,
            outcome=payload.outcome,
            action_taken=payload.action_taken,
            items_count=retain_resp.items_count,
        )


def _extract_incident_id(memory: RecalledMemory) -> str | None:
    """Resolve incident_id from metadata, document_id, tags, or text."""
    meta_id = memory.metadata.get("incident_id")
    if isinstance(meta_id, str) and meta_id.strip():
        return meta_id.strip()
    if memory.document_id and memory.document_id.strip():
        return memory.document_id.strip()
    for tag in memory.tags:
        if tag.startswith("incident:"):
            candidate = tag.split(":", 1)[1].strip()
            if candidate:
                return candidate
    match = _INCIDENT_ID_RE.search(memory.text)
    return match.group(1) if match else None


def _extract_tag_value(tags: list[str], prefix: str) -> str | None:
    """Return the value after '<prefix>:' from the first matching tag."""
    for tag in tags:
        if tag.startswith(f"{prefix}:"):
            val = tag.split(":", 1)[1].strip()
            if val:
                return val
    return None


def _extract_outcome(items: list[RecalledMemory]) -> str:
    """Extract canonical outcome ('Resolved', 'Failed', 'False positive') from a group."""
    for item in items:
        meta_outcome = item.metadata.get("outcome")
        if isinstance(meta_outcome, str) and meta_outcome.strip():
            return meta_outcome.strip()
    for item in items:
        tag_outcome = _extract_tag_value(item.tags, "outcome")
        if tag_outcome:
            return _OUTCOME_BY_TAG.get(tag_outcome.lower(), tag_outcome)
    for item in items:
        if item.context and item.context.startswith("security_incident:"):
            parts = item.context.split(":", 2)
            if len(parts) == 3 and parts[2].strip():
                return parts[2].strip()
    return "Unknown"


def _clean_memory_text(text: str) -> str:
    """Strip Hindsight temporal/location suffix (' | When: ...') for concise display."""
    return text.split(" | When:", 1)[0].strip()


def _extract_cause(items: list[RecalledMemory], actions_taken: str) -> str:
    """Extract root cause from recalled memory texts in the group."""
    for item in items:
        for line in item.text.splitlines():
            if line.strip().lower().startswith("root cause:"):
                return line.split(":", 1)[1].strip()
    for item in items:
        if "root cause" in item.text.lower():
            return _clean_memory_text(item.text)
    for item in items:
        cleaned = _clean_memory_text(item.text)
        if cleaned and cleaned != actions_taken and item.type != "experience":
            return cleaned
    return "Not explicitly recalled"


def _extract_actions_taken(items: list[RecalledMemory]) -> str:
    """Extract remediation actions taken from metadata or recalled experience texts."""
    for item in items:
        action = item.metadata.get("action_taken")
        if isinstance(action, str) and action.strip():
            return action.strip()
    for item in items:
        for line in item.text.splitlines():
            if line.strip().lower().startswith("action taken:"):
                return line.split(":", 1)[1].strip()
    for item in items:
        if item.type == "experience" or "remediation" in item.text.lower():
            return _clean_memory_text(item.text)
    return "Not explicitly recalled"


def _extract_domain_terms(text: str) -> set[str]:
    """Extract meaningful domain, service, and attack-type tokens from text."""
    terms: set[str] = set()
    for token in _TOKEN_RE.findall(text.lower()):
        candidates = [token]
        if "-" in token:
            candidates.extend(token.split("-"))
        for part in candidates:
            if part.isdigit() and len(part) < 4 and part not in _KNOWN_PORTS_OR_STATUS:
                continue
            if part == "s3" or (len(part) >= 3 and part not in _GENERIC_ALERT_WORDS):
                normalized = part[:-1] if len(part) > 4 and part.endswith("s") else part
                if normalized not in _GENERIC_ALERT_WORDS:
                    terms.add(normalized)
    return terms


def _is_relevant_to_alert(group: GroupedIncident, alert_text: str) -> bool:
    """Return True if the incident shares the alert's service or >=2 attack-type domain terms."""
    alert_lower = alert_text.lower()
    if group.service and group.service.lower() in alert_lower:
        return True

    alert_terms = _extract_domain_terms(alert_text)
    if not alert_terms:
        return True

    incident_blob = " ".join(
        part
        for part in [
            group.title or "",
            group.service or "",
            group.cause,
            group.actions_taken,
            *group.memory_snippets,
        ]
        if part
    )
    incident_terms = _extract_domain_terms(incident_blob)
    min_overlap = 1 if len(alert_terms) <= 3 else 2
    return len(alert_terms & incident_terms) >= min_overlap


def _select_top_incidents(groups: list[GroupedIncident], max_incidents: int) -> list[GroupedIncident]:
    """Keep top max_incidents while ensuring relevant Failed and False positive records are not dropped."""
    if len(groups) <= max_incidents:
        return groups

    selected = list(groups[:max_incidents])
    remaining = groups[max_incidents:]

    def _replace_last_resolved(candidate: GroupedIncident) -> None:
        for idx in range(len(selected) - 1, 0, -1):
            if selected[idx].outcome not in {"Failed", "False positive"}:
                selected[idx] = candidate
                return

    if not any(g.outcome == "Failed" for g in selected):
        rem_failed = next((g for g in remaining if g.outcome == "Failed"), None)
        if rem_failed is not None:
            _replace_last_resolved(rem_failed)

    if not any(g.outcome == "False positive" for g in selected):
        rem_fp = next((g for g in remaining if g.outcome == "False positive"), None)
        if rem_fp is not None:
            _replace_last_resolved(rem_fp)

    selected.sort(key=lambda g: g.relevance_rank)
    return selected


def group_recalled_memories(
    memories: list[RecalledMemory],
    max_incidents: int = 3,
    alert_text: str | None = None,
) -> list[GroupedIncident]:
    """Group recalled Hindsight memories by incident_id and keep the most relevant incidents."""
    if max_incidents <= 0:
        return []

    buckets: dict[str, tuple[int, list[RecalledMemory]]] = {}
    for idx, memory in enumerate(memories):
        incident_id = _extract_incident_id(memory)
        if not incident_id:
            continue
        if incident_id not in buckets:
            buckets[incident_id] = (idx + 1, [memory])
        else:
            buckets[incident_id][1].append(memory)

    grouped: list[GroupedIncident] = []
    for incident_id, (rank, items) in buckets.items():
        title = next(
            (str(it.metadata["title"]).strip() for it in items if it.metadata.get("title")),
            None,
        )
        service = next(
            (
                str(it.metadata["service"]).strip()
                for it in items
                if it.metadata.get("service")
            ),
            None,
        ) or next((val for it in items if (val := _extract_tag_value(it.tags, "service"))), None)
        severity = next(
            (
                str(it.metadata["severity"]).strip()
                for it in items
                if it.metadata.get("severity")
            ),
            None,
        ) or next((val for it in items if (val := _extract_tag_value(it.tags, "severity"))), None)

        actions_taken = _extract_actions_taken(items)
        cause = _extract_cause(items, actions_taken)
        outcome = _extract_outcome(items)

        snippets: list[str] = []
        for it in items:
            cleaned = _clean_memory_text(it.text)
            if cleaned and cleaned not in snippets:
                snippets.append(cleaned)
            if len(snippets) >= 4:
                break

        grouped.append(
            GroupedIncident(
                incident_id=incident_id,
                title=title,
                service=service,
                severity=severity,
                cause=cause,
                actions_taken=actions_taken,
                outcome=outcome,
                relevance_rank=rank,
                memory_count=len(items),
                memory_snippets=snippets,
            )
        )

    grouped.sort(key=lambda g: g.relevance_rank)
    if alert_text:
        grouped = [g for g in grouped if _is_relevant_to_alert(g, alert_text)]
    return _select_top_incidents(grouped, max_incidents=max_incidents)
