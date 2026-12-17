"""Stage 3 unit tests: feedback recording endpoint and deterministic failed-before warnings."""

import json
from pathlib import Path
from types import SimpleNamespace

from fastapi.testclient import TestClient

from app.agent import TriageAgentService
from app.config import Settings
from app.main import app, get_memory_service, get_triage_agent
from app.memory import HindsightMemoryService
from tests.test_stage1 import InMemoryHindsightSpy


def _make_settings() -> Settings:
    data_path = Path(__file__).resolve().parents[2] / "data" / "incidents.json"
    return Settings(
        HINDSIGHT_BASE_URL="http://localhost:8888",
        HINDSIGHT_BANK_ID="test-bank",
        GROQ_API_KEY="test-groq-key",
        GROQ_MODEL="openai/gpt-oss-120b",
        incidents_data_path=data_path,
    )


class ForgetfulGroqClient:
    """Fake Groq client that omits failed warnings to prove code builds them deterministically."""

    def __init__(self) -> None:
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    async def _create(self, **kwargs):
        payload = {
            "summary": "Investigating Nginx 502 spike.",
            "recommended_actions": ["Check upstream workers"],
            "avoid_actions": [],
            "cited_incident_ids": [],
            "reasoning": "Generic check.",
        }
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps(payload)))]
        )


def test_feedback_recording_generates_unique_id_and_triggers_deterministic_warning() -> None:
    spy = InMemoryHindsightSpy()
    settings = _make_settings()
    mem_service = HindsightMemoryService(settings=settings, client=spy)
    agent = TriageAgentService(
        settings=settings,
        memory_service=mem_service,
        groq_client=ForgetfulGroqClient(),
    )
    app.dependency_overrides[get_memory_service] = lambda: mem_service
    app.dependency_overrides[get_triage_agent] = lambda: agent

    try:
        client = TestClient(app)

        fb_resp = client.post(
            "/api/feedback",
            json={
                "alert_text": "Nginx 502 Bad Gateway spike on edge-proxy-01 upstream timeout",
                "service": "edge-proxy-01",
                "action_taken": "Increased worker_connections from 1024 to 4096 without fixing upstream pool",
                "outcome": "Failed",
                "bank_id": "stage3-unit-bank",
            },
        )
        assert fb_resp.status_code == 200
        fb_data = fb_resp.json()
        assert fb_data["status"] == "retained"
        assert fb_data["bank_id"] == "stage3-unit-bank"
        assert fb_data["outcome"] == "Failed"
        generated_id = fb_data["incident_id"]
        assert generated_id.startswith("INC-FB-")

        # Memory-on triage must emit deterministic failed_before_warnings even if LLM omits it
        triage_on = client.post(
            "/api/triage",
            json={
                "alert_text": "Nginx 502 Bad Gateway spike on edge-proxy-01",
                "use_memory": True,
                "bank_id": "stage3-unit-bank",
            },
        )
        assert triage_on.status_code == 200
        on_data = triage_on.json()
        warnings = on_data["failed_before_warnings"]
        assert len(warnings) == 1
        assert warnings[0]["incident_id"] == generated_id
        assert "Increased worker_connections" in warnings[0]["failed_action"]
        assert generated_id in warnings[0]["warning_message"]

        # Memory-off triage must have no failed_before_warnings
        triage_off = client.post(
            "/api/triage",
            json={
                "alert_text": "Nginx 502 Bad Gateway spike on edge-proxy-01",
                "use_memory": False,
                "bank_id": "stage3-unit-bank",
            },
        )
        assert triage_off.status_code == 200
        assert triage_off.json()["failed_before_warnings"] == []
    finally:
        app.dependency_overrides.clear()
