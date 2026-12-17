"""Stage 2 unit tests: grouping, Failed/False-positive retention, memory-off isolation, and citation validation."""

import json
from pathlib import Path
from types import SimpleNamespace

from fastapi.testclient import TestClient

from app.agent import TriageAgentService
from app.config import Settings
from app.main import app, get_triage_agent
from app.memory import HindsightMemoryService, group_recalled_memories
from app.models import RecalledMemory


def _make_settings() -> Settings:
    data_path = Path(__file__).resolve().parents[2] / "data" / "incidents.json"
    return Settings(
        HINDSIGHT_BASE_URL="http://localhost:8888",
        HINDSIGHT_BANK_ID="test-bank",
        GROQ_API_KEY="test-groq-key",
        GROQ_MODEL="openai/gpt-oss-120b",
        incidents_data_path=data_path,
    )


def _mem(
    inc_id: str,
    outcome: str,
    text: str,
    mem_type: str = "world",
    action_taken: str = "Applied fix",
) -> RecalledMemory:
    slug = outcome.lower().replace(" ", "_")
    return RecalledMemory(
        id=f"id-{inc_id}-{mem_type}",
        text=text,
        type=mem_type,
        document_id=inc_id if mem_type != "observation" else None,
        tags=[f"incident:{inc_id}", f"outcome:{slug}", "service:api", "severity:high"],
        metadata=(
            {}
            if mem_type == "observation"
            else {
                "incident_id": inc_id,
                "service": "api",
                "severity": "high",
                "outcome": outcome,
                "title": f"Title {inc_id}",
                "action_taken": action_taken,
            }
        ),
    )


def test_group_recalled_memories_keeps_top_3_and_preserves_failed_and_false_positive() -> None:
    memories = [
        _mem("INC-001", "Resolved", "Root cause: port 22 open", "world", "Enabled Fail2Ban"),
        _mem("INC-001", "Resolved", "The root cause of Incident INC-001 was port 22 open.", "observation"),
        _mem("INC-003", "Resolved", "Root cause: Redis open", "world", "Bound Redis to VPC"),
        _mem("INC-006", "Resolved", "Root cause: Botnet flood", "world", "WAF rate limit"),
        _mem("INC-002", "Failed", "Root cause: Redis no auth", "world", "Restarted Redis only"),
        _mem("INC-004", "False positive", "Root cause: Nightly dbt job", "world", "Verified IAM role"),
    ]

    grouped = group_recalled_memories(memories, max_incidents=3)
    ids = [g.incident_id for g in grouped]
    outcomes = {g.incident_id: g.outcome for g in grouped}

    assert len(grouped) == 3
    assert "INC-001" in ids
    assert "INC-002" in ids
    assert "INC-004" in ids
    assert outcomes["INC-002"] == "Failed"
    assert outcomes["INC-004"] == "False positive"
    assert grouped[0].cause == "port 22 open"
    assert grouped[0].actions_taken == "Enabled Fail2Ban"


class RecordingMemoryService(HindsightMemoryService):
    """Spy memory service that records whether recall_incidents was called."""

    def __init__(self, settings: Settings, results: list[RecalledMemory]) -> None:
        super().__init__(settings=settings, client=None)
        self.recall_calls: list[str] = []
        self._results = results

    async def recall_incidents(self, query: str, bank_id: str | None = None, **kwargs):
        self.recall_calls.append(query)
        return SimpleNamespace(
            bank_id=self.resolve_bank_id(bank_id),
            query=query,
            count=len(self._results),
            results=self._results,
        )


class RecordingGroqClient:
    """Fake Groq AsyncGroq client recording prompts and returning controlled JSON."""

    def __init__(self, payload: dict) -> None:
        self.recorded_messages: list[list[dict[str, str]]] = []
        self._payload = payload
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    async def _create(self, **kwargs):
        self.recorded_messages.append(kwargs["messages"])
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps(self._payload)))]
        )


def test_memory_off_receives_no_recalled_data_and_rejects_unrecalled_citations() -> None:
    settings = _make_settings()
    recalled = [
        _mem("INC-001", "Resolved", "Root cause: SSH port 22 open", "world", "Enabled Fail2Ban"),
    ]
    mem_service = RecordingMemoryService(settings=settings, results=recalled)
    groq_client = RecordingGroqClient(
        {
            "summary": "Possible SSH brute force (similar to INC-999).",
            "recommended_actions": ["Restrict port 22"],
            "avoid_actions": ["Do not ignore"],
            "cited_incident_ids": ["INC-001", "INC-999"],
            "reasoning": "Based on INC-001 and INC-999.",
        }
    )
    agent = TriageAgentService(settings=settings, memory_service=mem_service, groq_client=groq_client)
    app.dependency_overrides[get_triage_agent] = lambda: agent

    try:
        client = TestClient(app)

        # Memory-off: must NOT call recall and must reject all cited IDs
        off_resp = client.post("/api/triage", json={"alert_text": "400 failed SSH logins", "use_memory": False})
        assert off_resp.status_code == 200
        off_data = off_resp.json()
        assert mem_service.recall_calls == []
        assert off_data["recalled_incidents"] == []
        assert off_data["recommendation"]["cited_incident_ids"] == []
        assert set(off_data["recommendation"]["rejected_incident_ids"]) == {"INC-001", "INC-999"}
        off_prompt_text = "\n".join(m["content"] for m in groq_client.recorded_messages[0])
        assert "Enabled Fail2Ban" not in off_prompt_text
        assert "INC-001" not in off_prompt_text

        # Memory-on: keeps INC-001, rejects INC-999
        on_resp = client.post("/api/triage", json={"alert_text": "400 failed SSH logins", "use_memory": True})
        assert on_resp.status_code == 200
        on_data = on_resp.json()
        assert len(mem_service.recall_calls) == 1
        assert [inc["incident_id"] for inc in on_data["recalled_incidents"]] == ["INC-001"]
        assert on_data["recommendation"]["cited_incident_ids"] == ["INC-001"]
        assert on_data["recommendation"]["rejected_incident_ids"] == ["INC-999"]
    finally:
        app.dependency_overrides.clear()


def test_unrelated_false_positive_is_excluded_even_when_fewer_than_3_relevant() -> None:
    redis_alert = (
        "Sudden Redis cache miss spike (99%) and INFO keyspace=0 on cache-prod-02; "
        "suspicious connection on port 6379 from external IP 45.155.205.91."
    )
    memories = [
        RecalledMemory(
            id="m-003",
            text="Root cause of INC-003 was Redis bound to public interface without ACL.",
            type="world",
            document_id="INC-003",
            tags=["incident:INC-003", "outcome:resolved", "service:cache-prod-02", "severity:critical"],
            metadata={
                "incident_id": "INC-003",
                "service": "cache-prod-02",
                "severity": "critical",
                "outcome": "Resolved",
                "title": "Follow-up Redis Exposure Lockdown on cache-prod-02",
                "action_taken": "Bound Redis to private VPC IP 10.0.4.12 and closed port 6379.",
            },
        ),
        RecalledMemory(
            id="m-002",
            text="The root cause of incident INC-002 is Redis port 6379 bound to 0.0.0.0.",
            type="world",
            document_id="INC-002",
            tags=["incident:INC-002", "outcome:failed", "service:cache-prod-02", "severity:critical"],
            metadata={
                "incident_id": "INC-002",
                "service": "cache-prod-02",
                "severity": "critical",
                "outcome": "Failed",
                "title": "Unauthenticated Redis FLUSHALL on cache-prod-02",
                "action_taken": "Restarted Redis service without changing bind address.",
            },
        ),
        RecalledMemory(
            id="m-004",
            text="The root cause of the spike was a scheduled nightly dbt/Snowflake backfill job.",
            type="world",
            document_id="INC-004",
            tags=["incident:INC-004", "outcome:false_positive", "service:analytics-worker-03", "severity:medium"],
            metadata={
                "incident_id": "INC-004",
                "service": "analytics-worker-03",
                "severity": "medium",
                "outcome": "False positive",
                "title": "Large S3 Outbound Transfer from analytics-worker-03",
                "action_taken": "Verified IAM role ARN matched role/analytics-nightly-sync.",
            },
        ),
        RecalledMemory(
            id="m-010",
            text="GitHub event cache and forks retained the IAM key after force push.",
            type="world",
            document_id="INC-010",
            tags=["incident:INC-010", "outcome:failed", "service:iam-prod", "severity:critical"],
            metadata={
                "incident_id": "INC-010",
                "service": "iam-prod",
                "severity": "critical",
                "outcome": "Failed",
                "title": "AWS IAM Key Exposed in GitHub Commit",
                "action_taken": "Rewrote git history without deactivating key in IAM.",
            },
        ),
    ]

    grouped = group_recalled_memories(memories, max_incidents=3, alert_text=redis_alert)
    ids = [g.incident_id for g in grouped]

    assert ids == ["INC-003", "INC-002"]
    assert "INC-004" not in ids
    assert "INC-010" not in ids
