"""Stage 2 Groq triage agent with memory-off vs memory-on paths and citation validation."""

import json
import re
from typing import Any

from groq import AsyncGroq

from app.config import Settings
from app.memory import HindsightMemoryService, group_recalled_memories
from app.models import (
    FailedBeforeWarning,
    GroupedIncident,
    TriageCompareResponse,
    TriageRecommendation,
    TriageResponse,
)

_INCIDENT_ID_RE = re.compile(r"\b(INC-[A-Z0-9]+(?:-[A-Z0-9]+)*)\b")


class AgentServiceError(RuntimeError):
    """Raised when Groq LLM triage fails or configuration is missing."""


def _build_memory_off_messages(alert_text: str) -> list[dict[str, str]]:
    """Build Groq prompt messages with zero recalled incident data."""
    system_prompt = (
        "You are an on-call security incident response assistant.\n"
        "You have NO access to past incident memory for this request.\n"
        "Analyze the incoming alert using general security engineering best practices only.\n"
        "Do NOT invent or cite any past incident IDs.\n"
        "Respond strictly as a JSON object with keys:\n"
        '- "summary": string (concise triage summary)\n'
        '- "recommended_actions": array of strings (concrete remediation steps)\n'
        '- "avoid_actions": array of strings (risky actions to avoid)\n'
        '- "cited_incident_ids": array of strings (must be [] since no past incidents were provided)\n'
        '- "reasoning": string (brief explanation)'
    )
    user_prompt = f"Incoming security alert:\n{alert_text}"
    return [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_prompt},
    ]


def _format_grouped_incidents(incidents: list[GroupedIncident]) -> str:
    """Format grouped recalled incidents (cause, actions taken, outcome) for the prompt."""
    if not incidents:
        return "No relevant past incidents were recalled from memory."

    blocks: list[str] = []
    for inc in incidents:
        title_part = f" — {inc.title}" if inc.title else ""
        service_part = inc.service or "unknown"
        severity_part = inc.severity or "unknown"
        blocks.append(
            f"[{inc.incident_id}{title_part}]\n"
            f"Service: {service_part} | Severity: {severity_part} | Outcome: {inc.outcome}\n"
            f"Cause: {inc.cause}\n"
            f"Actions Taken: {inc.actions_taken}"
        )
    return "\n\n".join(blocks)


def _build_memory_on_messages(
    alert_text: str,
    grouped_incidents: list[GroupedIncident],
) -> list[dict[str, str]]:
    """Build Groq prompt messages grounded in the top grouped Hindsight incidents."""
    system_prompt = (
        "You are Déjà Vu, an on-call security incident response assistant with organizational memory.\n"
        "Use the recalled past incidents below to guide triage:\n"
        "1. Prioritize proven fixes from Resolved incidents when applicable.\n"
        "2. Explicitly warn against repeating actions from Failed incidents in avoid_actions.\n"
        "3. Highlight False positive patterns if a recalled incident suggests benign activity.\n"
        "4. Cite ONLY incident IDs that appear in the Recalled Past Incidents list below. "
        "Never invent or cite any incident ID not in that list.\n"
        "Respond strictly as a JSON object with keys:\n"
        '- "summary": string (concise triage summary referencing relevant past incidents)\n'
        '- "recommended_actions": array of strings (concrete remediation steps)\n'
        '- "avoid_actions": array of strings (actions to avoid, especially failed past fixes)\n'
        '- "cited_incident_ids": array of strings (exact incident_ids used from the recalled list)\n'
        '- "reasoning": string (why these recommendations fit, citing the incident IDs)'
    )
    recalled_block = _format_grouped_incidents(grouped_incidents)
    user_prompt = (
        f"Incoming security alert:\n{alert_text}\n\n"
        f"Recalled Past Incidents (top {len(grouped_incidents)}):\n{recalled_block}"
    )
    return [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_prompt},
    ]


def _extract_raw_json(content: str) -> dict[str, Any]:
    """Parse JSON from model response, stripping markdown code fences if present."""
    text = content.strip()
    if text.startswith("```"):
        lines = text.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip().startswith("```"):
            lines = lines[:-1]
        text = "\n".join(lines).strip()
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError as exc:
        raise AgentServiceError(f"Groq returned invalid JSON: {exc}") from exc
    if not isinstance(parsed, dict):
        raise AgentServiceError("Groq JSON response must be an object")
    return parsed


def _normalize_string_list(value: Any) -> list[str]:
    """Coerce a JSON field into a clean list of non-empty strings."""
    if not isinstance(value, list):
        return []
    return [str(item).strip() for item in value if str(item).strip()]


def _validate_citations(
    parsed: dict[str, Any],
    allowed_ids: set[str],
) -> tuple[list[str], list[str]]:
    """Keep only cited IDs that were actually recalled; reject all others."""
    raw_cited = _normalize_string_list(parsed.get("cited_incident_ids"))

    text_blobs = [
        str(parsed.get("summary", "")),
        str(parsed.get("reasoning", "")),
        *_normalize_string_list(parsed.get("recommended_actions")),
        *_normalize_string_list(parsed.get("avoid_actions")),
    ]
    mentioned_ids = _INCIDENT_ID_RE.findall("\n".join(text_blobs))

    candidates: list[str] = []
    for cid in [*raw_cited, *mentioned_ids]:
        if cid not in candidates:
            candidates.append(cid)

    valid: list[str] = []
    rejected: list[str] = []
    for cid in candidates:
        if cid in allowed_ids:
            valid.append(cid)
        else:
            rejected.append(cid)

    return valid, rejected


def build_failed_before_warnings(
    grouped_incidents: list[GroupedIncident],
) -> list[FailedBeforeWarning]:
    """Build deterministic 'failed before' warnings in code from relevant Failed incidents."""
    warnings: list[FailedBeforeWarning] = []
    for inc in grouped_incidents:
        if inc.outcome != "Failed":
            continue
        service_label = inc.service or "this service"
        warnings.append(
            FailedBeforeWarning(
                incident_id=inc.incident_id,
                service=inc.service,
                failed_action=inc.actions_taken,
                cause=inc.cause,
                warning_message=(
                    f"FAILED BEFORE ({inc.incident_id}): '{inc.actions_taken}' "
                    f"previously failed for {service_label} (Cause: {inc.cause})."
                ),
            )
        )
    return warnings


class TriageAgentService:
    """Service orchestrating memory-off and memory-on triage via Groq."""

    def __init__(
        self,
        settings: Settings,
        memory_service: HindsightMemoryService,
        groq_client: Any | None = None,
    ) -> None:
        self.settings = settings
        self.memory_service = memory_service
        self._groq_client = groq_client

    def _get_groq_client(self) -> Any:
        if self._groq_client is None:
            if not self.settings.groq_api_key:
                raise AgentServiceError("GROQ_API_KEY is not configured in environment / .env")
            self._groq_client = AsyncGroq(api_key=self.settings.groq_api_key)
        return self._groq_client

    async def triage(
        self,
        alert_text: str,
        use_memory: bool = True,
        bank_id: str | None = None,
    ) -> TriageResponse:
        """Run alert triage with or without Hindsight memory."""
        grouped_incidents: list[GroupedIncident] = []
        resolved_bank_id: str | None = None

        if use_memory:
            resolved_bank_id = self.memory_service.resolve_bank_id(bank_id)
            recall_resp = await self.memory_service.recall_incidents(
                query=alert_text,
                bank_id=resolved_bank_id,
            )
            grouped_incidents = group_recalled_memories(
                recall_resp.results,
                max_incidents=3,
                alert_text=alert_text,
            )
            messages = _build_memory_on_messages(alert_text, grouped_incidents)
        else:
            messages = _build_memory_off_messages(alert_text)

        try:
            client = self._get_groq_client()
            completion = await client.chat.completions.create(
                model=self.settings.groq_model,
                messages=messages,
                temperature=0.2,
                response_format={"type": "json_object"},
            )
            raw_content = completion.choices[0].message.content or ""
        except AgentServiceError:
            raise
        except Exception as exc:
            raise AgentServiceError(f"Groq API call failed: {exc}") from exc

        parsed = _extract_raw_json(raw_content)
        allowed_ids = {inc.incident_id for inc in grouped_incidents}
        cited_ids, rejected_ids = _validate_citations(parsed, allowed_ids)
        failed_before_warnings = build_failed_before_warnings(grouped_incidents)

        recommendation = TriageRecommendation(
            summary=str(parsed.get("summary", "")).strip(),
            recommended_actions=_normalize_string_list(parsed.get("recommended_actions")),
            avoid_actions=_normalize_string_list(parsed.get("avoid_actions")),
            cited_incident_ids=cited_ids,
            rejected_incident_ids=rejected_ids,
            reasoning=str(parsed.get("reasoning", "")).strip(),
        )

        return TriageResponse(
            use_memory=use_memory,
            alert_text=alert_text,
            bank_id=resolved_bank_id,
            model=self.settings.groq_model,
            recalled_incidents=grouped_incidents,
            failed_before_warnings=failed_before_warnings,
            recommendation=recommendation,
        )

    async def compare(
        self,
        alert_text: str,
        bank_id: str | None = None,
    ) -> TriageCompareResponse:
        """Run both memory-off and memory-on triage for the same alert."""
        without_memory = await self.triage(alert_text=alert_text, use_memory=False)
        with_memory = await self.triage(alert_text=alert_text, use_memory=True, bank_id=bank_id)
        return TriageCompareResponse(
            alert_text=alert_text,
            without_memory=without_memory,
            with_memory=with_memory,
        )
