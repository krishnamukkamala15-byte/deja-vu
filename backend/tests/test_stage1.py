"""Stage 1 tests: dataset integrity, duplicate-safe seeding, retain/recall API, and error handling."""

import json
from pathlib import Path
from types import SimpleNamespace

from fastapi.testclient import TestClient
import pytest

from app.config import Settings
from app.main import app, get_memory_service
from app.memory import HindsightMemoryService, load_incidents_dataset


class InMemoryHindsightSpy:
    """Test double mimicking hindsight_client.Hindsight async methods for unit tests."""

    def __init__(self, fail_connect: bool = False) -> None:
        self.fail_connect = fail_connect
        self.banks: dict[str, dict] = {}
        self.documents: dict[str, dict[str, dict]] = {}

    async def aget_version(self) -> SimpleNamespace:
        if self.fail_connect:
            raise ConnectionError("Connection refused: Hindsight not running")
        return SimpleNamespace(api_version="1.0.0-test")

    async def acreate_bank(self, bank_id: str, **kwargs) -> SimpleNamespace:
        if self.fail_connect:
            raise ConnectionError("Connection refused: Hindsight not running")
        self.banks[bank_id] = kwargs
        self.documents.setdefault(bank_id, {})
        return SimpleNamespace(bank_id=bank_id)

    async def alist_documents(self, bank_id: str, limit: int = 100, offset: int = 0) -> SimpleNamespace:
        if self.fail_connect:
            raise ConnectionError("Connection refused: Hindsight not running")
        docs = list(self.documents.get(bank_id, {}).keys())
        sliced = docs[offset : offset + limit]
        items = [SimpleNamespace(id=doc_id) for doc_id in sliced]
        return SimpleNamespace(items=items, total=len(docs))

    async def aretain(
        self,
        bank_id: str,
        content: str,
        document_id: str,
        timestamp: str | None = None,
        context: str | None = None,
        metadata: dict[str, str] | None = None,
        tags: list[str] | None = None,
        update_mode: str | None = None,
    ) -> SimpleNamespace:
        if self.fail_connect:
            raise ConnectionError("Connection refused: Hindsight not running")
        self.documents.setdefault(bank_id, {})[document_id] = {
            "content": content,
            "timestamp": timestamp,
            "context": context,
            "metadata": metadata or {},
            "tags": tags or [],
            "update_mode": update_mode,
        }
        return SimpleNamespace(success=True, bank_id=bank_id, items_count=1)

    async def arecall(
        self,
        bank_id: str,
        query: str,
        max_tokens: int = 2048,
        budget: str = "mid",
    ) -> SimpleNamespace:
        if self.fail_connect:
            raise ConnectionError("Connection refused: Hindsight not running")
        query_terms = {term.lower() for term in query.split() if len(term) > 2}
        matches = []
        for doc_id, doc in self.documents.get(bank_id, {}).items():
            haystack = doc["content"].lower()
            if any(term in haystack for term in query_terms):
                matches.append(
                    SimpleNamespace(
                        id=f"mem-{doc_id}",
                        text=doc["content"],
                        type="world",
                        document_id=doc_id,
                        context=doc["context"],
                        tags=doc["tags"],
                        metadata=doc["metadata"],
                        occurred_start=doc["timestamp"],
                        occurred_end=doc["timestamp"],
                    )
                )
        return SimpleNamespace(results=matches[:5])


def _make_settings() -> Settings:
    data_path = Path(__file__).resolve().parents[2] / "data" / "incidents.json"
    return Settings(
        HINDSIGHT_BASE_URL="http://localhost:8888",
        HINDSIGHT_BANK_ID="test-bank",
        incidents_data_path=data_path,
    )


def test_dataset_has_18_unique_incidents_with_failures_and_false_positives() -> None:
    data_path = Path(__file__).resolve().parents[2] / "data" / "incidents.json"
    incidents = load_incidents_dataset(data_path)

    assert len(incidents) == 18
    ids = [inc.incident_id for inc in incidents]
    assert len(set(ids)) == 18

    outcomes = {inc.outcome for inc in incidents}
    assert outcomes == {"Resolved", "Failed", "False positive"}
    assert sum(1 for inc in incidents if inc.outcome == "Failed") >= 4
    assert sum(1 for inc in incidents if inc.outcome == "False positive") >= 3


def test_dataset_loader_rejects_duplicate_ids(tmp_path: Path) -> None:
    dup_file = tmp_path / "dup.json"
    sample = {
        "incident_id": "INC-DUP",
        "timestamp": "2026-10-01T00:00:00Z",
        "title": "Test",
        "service": "api",
        "severity": "low",
        "alert_text": "test alert",
        "root_cause": "test cause",
        "action_taken": "test fix",
        "outcome": "Resolved",
        "outcome_notes": "worked",
    }
    dup_file.write_text(json.dumps([sample, sample]), encoding="utf-8")

    with pytest.raises(ValueError, match="Duplicate incident_id"):
        load_incidents_dataset(dup_file)


def test_seed_retain_and_recall_duplicate_safe() -> None:
    spy = InMemoryHindsightSpy()
    settings = _make_settings()
    service = HindsightMemoryService(settings=settings, client=spy)
    app.dependency_overrides[get_memory_service] = lambda: service

    try:
        client = TestClient(app)

        # 1. GET /api/incidents
        inc_resp = client.get("/api/incidents")
        assert inc_resp.status_code == 200
        assert len(inc_resp.json()) == 18

        # 2. First seed retains all 18
        seed1 = client.post("/api/memory/seed")
        assert seed1.status_code == 200
        body1 = seed1.json()
        assert body1["total_in_dataset"] == 18
        assert body1["retained_count"] == 18
        assert body1["skipped_count"] == 0

        # 3. Second seed skips all 18 (zero duplicates)
        seed2 = client.post("/api/memory/seed")
        assert seed2.status_code == 200
        body2 = seed2.json()
        assert body2["retained_count"] == 0
        assert body2["skipped_count"] == 18

        # 4. Recall returns matching Redis incident (including Failed fix)
        recall_resp = client.post("/api/memory/recall", json={"query": "Redis FLUSHALL port 6379"})
        assert recall_resp.status_code == 200
        recall_data = recall_resp.json()
        assert recall_data["count"] >= 1
        recalled_doc_ids = {item["document_id"] for item in recall_data["results"]}
        assert "INC-002" in recalled_doc_ids or "INC-003" in recalled_doc_ids

        # 5. Retain single new incident, then verify duplicate skip
        new_incident = {
            "incident_id": "INC-019",
            "timestamp": "2026-12-01T10:00:00Z",
            "title": "Test S3 Bucket Policy Drift",
            "service": "s3-assets",
            "severity": "high",
            "alert_text": "Public-read ACL detected on s3-assets bucket",
            "root_cause": "Manual console ACL edit during debug",
            "action_taken": "Re-applied BlockPublicAcls via Terraform",
            "outcome": "Resolved",
            "outcome_notes": "Public access removed and verified",
        }
        ret1 = client.post("/api/memory/retain", json={"incident": new_incident})
        assert ret1.status_code == 200
        assert ret1.json()["status"] == "retained"

        ret2 = client.post("/api/memory/retain", json={"incident": new_incident})
        assert ret2.status_code == 200
        assert ret2.json()["status"] == "skipped_duplicate"
    finally:
        app.dependency_overrides.clear()


def test_health_and_error_when_hindsight_unreachable() -> None:
    spy = InMemoryHindsightSpy(fail_connect=True)
    settings = _make_settings()
    service = HindsightMemoryService(settings=settings, client=spy)
    app.dependency_overrides[get_memory_service] = lambda: service

    try:
        client = TestClient(app)

        health_resp = client.get("/health")
        assert health_resp.status_code == 200
        health_body = health_resp.json()
        assert health_body["status"] == "degraded"
        assert health_body["hindsight_connected"] is False
        assert "Connection refused" in health_body["hindsight_error"]

        recall_resp = client.post("/api/memory/recall", json={"query": "ssh brute force"})
        assert recall_resp.status_code == 502
    finally:
        app.dependency_overrides.clear()
