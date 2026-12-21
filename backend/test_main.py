"""FieldIQ backend tests — synthetic data only."""

import uuid

import pytest
from fastapi.testclient import TestClient

from main import app

client = TestClient(app)

TECH = ("tech@fieldiq.demo", "tech1234")
ENGINEER = ("engineer@fieldiq.demo", "eng1234")
MANAGER = ("manager@fieldiq.demo", "mgr1234")
OTHER = ("other@fieldiq.demo", "other1234")


def login(email, password):
    resp = client.post("/api/v1/auth/login",
                       json={"email": email, "password": password})
    assert resp.status_code == 200, resp.text
    return resp.json()["access_token"]


def auth(email_password):
    return {"Authorization": f"Bearer {login(*email_password)}"}


@pytest.fixture(scope="module")
def tech():
    return auth(TECH)


@pytest.fixture(scope="module")
def engineer():
    return auth(ENGINEER)


@pytest.fixture(scope="module")
def manager():
    return auth(MANAGER)


@pytest.fixture(scope="module")
def other():
    return auth(OTHER)


# ---------------------------------------------------------------- health/auth

def test_health_both_paths_and_request_id():
    for path in ("/health", "/api/v1/health"):
        resp = client.get(path)
        assert resp.status_code == 200
        assert resp.json()["status"] == "ok"
        assert resp.headers.get("X-Request-Id")


def test_login_success_me_and_logout():
    token = login(*TECH)
    headers = {"Authorization": f"Bearer {token}"}
    resp = client.get("/api/v1/auth/me", headers=headers)
    assert resp.status_code == 200
    body = resp.json()
    assert body["email"] == "tech@fieldiq.demo"
    assert body["role"] == "technician"
    assert body["org_id"] == "org-1"

    resp = client.post("/api/v1/auth/logout", headers=headers)
    assert resp.status_code == 200
    # Token is invalid after logout.
    resp = client.get("/api/v1/auth/me", headers=headers)
    assert resp.status_code == 401


def test_login_failure_error_envelope():
    resp = client.post("/api/v1/auth/login",
                       json={"email": "tech@fieldiq.demo", "password": "wrong"})
    assert resp.status_code == 401
    body = resp.json()
    assert body["error"]["code"]
    assert body["error"]["message"]
    assert body["request_id"]
    assert resp.headers.get("X-Request-Id") == body["request_id"]


def test_unauthenticated_rejected():
    resp = client.get("/api/v1/equipment")
    assert resp.status_code == 401
    assert "error" in resp.json()


# ------------------------------------------------------------- tenant isolation

def test_tenant_isolation_equipment(tech, other):
    # Org-1 user cannot see org-2 equipment by id, QR, or history.
    for path in ("/api/v1/equipment/EQ-2001",
                 "/api/v1/equipment/qr/QR-EQ-2001",
                 "/api/v1/equipment/EQ-2001/history"):
        resp = client.get(path, headers=tech)
        assert resp.status_code == 404, path

    resp = client.get("/api/v1/equipment", headers=tech)
    ids = [e["id"] for e in resp.json()["items"]]
    assert "EQ-1001" in ids and "EQ-1002" in ids and "EQ-2001" not in ids

    # Other org sees only its own equipment.
    resp = client.get("/api/v1/equipment", headers=other)
    ids = [e["id"] for e in resp.json()["items"]]
    assert ids == ["EQ-2001"]
    resp = client.get("/api/v1/equipment/EQ-1001", headers=other)
    assert resp.status_code == 404


def test_tenant_isolation_work_orders_and_documents(tech, other):
    assert client.get("/api/v1/work-orders/WO-2001",
                      headers=tech).status_code == 404
    assert client.get("/api/v1/work-orders/WO-1001",
                      headers=other).status_code == 404
    assert client.get("/api/v1/documents/doc-other-org-manual/status",
                      headers=tech).status_code == 404
    # Cross-org equipment reference on chat / work order is a 404 too.
    resp = client.post("/api/v1/ai/chat", headers=tech,
                       json={"question": "pump cavitation",
                             "equipment_id": "EQ-2001"})
    assert resp.status_code == 404


def test_tenant_isolation_chat_retrieval(tech, other):
    # The other org's unique term must not be retrievable by org-1.
    resp = client.post("/api/v1/ai/chat", headers=tech,
                       json={"question": "What is the otherorgsecret value?"})
    assert resp.status_code == 200
    body = resp.json()
    assert body["insufficient_evidence"] is True
    assert "otherorgsecret" not in body["answer"]
    assert body["citations"] == []

    # ...but the owning org can retrieve it.
    resp = client.post("/api/v1/ai/chat", headers=other,
                       json={"question": "What is the otherorgsecret value?"})
    body = resp.json()
    assert body["insufficient_evidence"] is False
    assert body["citations"]


# ------------------------------------------------------------------ equipment

def test_equipment_search_and_qr(tech):
    resp = client.get("/api/v1/equipment", headers=tech,
                      params={"q": "compressor"})
    assert resp.status_code == 200
    ids = [e["id"] for e in resp.json()["items"]]
    assert ids == ["EQ-1002"]

    resp = client.get("/api/v1/equipment", headers=tech,
                      params={"q": "centrifugal pump"})
    assert "EQ-1001" in [e["id"] for e in resp.json()["items"]]

    for code in ("QR-EQ-1001", "EQ-1001"):
        resp = client.get(f"/api/v1/equipment/qr/{code}", headers=tech)
        assert resp.status_code == 200
        assert resp.json()["id"] == "EQ-1001"
        assert "Centrifugal Pump" in resp.json()["name"]

    resp = client.get("/api/v1/equipment/qr/QR-NOPE", headers=tech)
    assert resp.status_code == 404
    assert resp.json()["error"]["code"] == "not_found"


def test_equipment_history(tech):
    resp = client.get("/api/v1/equipment/EQ-1001/history", headers=tech)
    assert resp.status_code == 200
    body = resp.json()
    assert body["equipment_id"] == "EQ-1001"
    assert len(body["history"]) >= 2
    assert all(h["equipment_id"] == "EQ-1001" for h in body["history"])


# --------------------------------------------------------------------- AI chat

def test_chat_citations_grounded(tech):
    resp = client.post(
        "/api/v1/ai/chat", headers=tech,
        json={"question": "What causes pump cavitation?",
              "equipment_id": "EQ-1001"})
    assert resp.status_code == 200
    body = resp.json()
    assert body["insufficient_evidence"] is False
    assert "cavitation" in body["answer"].lower()
    assert body["citations"], "expected at least one citation"
    citation = body["citations"][0]
    assert citation["document"] == "Centrifugal Pump Operations Manual"
    assert citation["page"] == 12
    assert citation["chunk_id"]
    assert "cavitation" in citation["excerpt"].lower()
    # Extractive: answer text comes from the cited excerpt.
    assert citation["excerpt"] in body["answer"]


def test_chat_compressor_overheating(tech):
    resp = client.post(
        "/api/v1/ai/chat", headers=tech,
        json={"question": "Why is the air compressor overheating?",
              "equipment_id": "EQ-1002"})
    body = resp.json()
    assert body["insufficient_evidence"] is False
    assert body["citations"][0]["document"] == "Air Compressor Service Manual"
    assert body["citations"][0]["page"] == 9


def test_chat_insufficient_evidence(tech):
    resp = client.post(
        "/api/v1/ai/chat", headers=tech,
        json={"question": "How do I calibrate the quantum flux capacitor "
                          "on the warp drive?"})
    assert resp.status_code == 200
    body = resp.json()
    assert body["insufficient_evidence"] is True
    assert body["citations"] == []


def test_chat_safety_warning(tech):
    for question in (
        "How do I do lockout/tagout on the pump?",
        "Can I bypass interlock on the compressor?",
        "What about electrical work near high voltage?",
    ):
        resp = client.post("/api/v1/ai/chat", headers=tech,
                           json={"question": question})
        body = resp.json()
        assert body["safety_warning"], question
        warning = body["safety_warning"].lower()
        assert "approved" in warning
        assert "qualified" in warning


def test_chat_no_safety_warning_for_benign_question(tech):
    resp = client.post("/api/v1/ai/chat", headers=tech,
                       json={"question": "How often should I inspect the "
                                         "mechanical seal?"})
    body = resp.json()
    assert body["safety_warning"] is None
    assert body["insufficient_evidence"] is False


def test_ai_feedback(tech):
    resp = client.post("/api/v1/ai/feedback", headers=tech,
                       json={"rating": 5, "comment": "Helpful",
                             "question": "What causes pump cavitation?"})
    assert resp.status_code == 201
    assert resp.json()["status"] == "recorded"
    assert resp.json()["id"]

    resp = client.post("/api/v1/ai/feedback", headers=tech,
                       json={"rating": 99})
    assert resp.status_code == 422
    assert "error" in resp.json()


# ------------------------------------------------------------------ work orders

def test_work_order_create_idempotency_and_status_update(tech):
    key = f"test-{uuid.uuid4().hex}"
    headers = {**tech, "Idempotency-Key": key}
    payload = {"title": "Replace pump seal",
               "description": "Seal leaking at gland",
               "equipment_id": "EQ-1001", "priority": "High"}

    first = client.post("/api/v1/work-orders", headers=headers, json=payload)
    assert first.status_code == 201, first.text
    wo = first.json()
    assert wo["status"] == "Open"
    assert wo["priority"] == "High"
    assert wo["org_id"] == "org-1"

    # Replay with the same Idempotency-Key returns the same work order.
    second = client.post("/api/v1/work-orders", headers=headers, json=payload)
    assert second.status_code in (200, 201)
    assert second.json()["id"] == wo["id"]

    # Only one such work order exists.
    resp = client.get("/api/v1/work-orders", headers=tech,
                      params={"q": "Replace pump seal"})
    matches = [w for w in resp.json()["items"] if w["id"] == wo["id"]]
    assert len(matches) == 1

    # Status update through the allowed enum.
    resp = client.patch(f"/api/v1/work-orders/{wo['id']}", headers=tech,
                        json={"status": "In Progress"})
    assert resp.status_code == 200
    assert resp.json()["status"] == "In Progress"

    resp = client.patch(f"/api/v1/work-orders/{wo['id']}", headers=tech,
                        json={"status": "Waiting for Approval",
                              "priority": "Critical"})
    assert resp.json()["status"] == "Waiting for Approval"
    assert resp.json()["priority"] == "Critical"

    resp = client.get(f"/api/v1/work-orders/{wo['id']}", headers=tech)
    assert resp.json()["status"] == "Waiting for Approval"


def test_work_order_validation(tech):
    resp = client.post("/api/v1/work-orders", headers=tech,
                       json={"title": "Bad priority", "priority": "Urgent-ish"})
    assert resp.status_code == 422
    assert resp.json()["error"]["code"] == "validation_error"

    resp = client.post("/api/v1/work-orders", headers=tech,
                       json={"title": "Cross org", "equipment_id": "EQ-2001"})
    assert resp.status_code == 404

    resp = client.patch("/api/v1/work-orders/WO-1001", headers=tech,
                        json={"status": "Banana"})
    assert resp.status_code == 422

    resp = client.post("/api/v1/work-orders", headers=tech, json={})
    assert resp.status_code == 422
    assert "error" in resp.json()


# ------------------------------------------------------------------- documents

def test_document_ingestion_and_retrieval(engineer, tech):
    unique = f"zorblax{uuid.uuid4().hex[:8]}"
    resp = client.post(
        "/api/v1/documents", headers=engineer,
        json={"title": "Widget Alignment Guide",
              "text": (f"The {unique} alignment procedure requires checking "
                       f"the coupling guard and recording the {unique} "
                       "reading in the log book before restart."),
              "equipment_id": "EQ-1001"})
    assert resp.status_code == 201, resp.text
    doc = resp.json()
    assert doc["status"] == "completed"
    assert doc["chunk_count"] >= 1

    resp = client.get(f"/api/v1/documents/{doc['id']}/status", headers=tech)
    assert resp.status_code == 200
    assert resp.json()["status"] == "completed"

    # Newly ingested content is retrievable with a citation.
    resp = client.post("/api/v1/ai/chat", headers=tech,
                       json={"question": f"What is the {unique} procedure?",
                             "equipment_id": "EQ-1001"})
    body = resp.json()
    assert body["insufficient_evidence"] is False
    assert any(c["document"] == "Widget Alignment Guide"
               for c in body["citations"])

    # Deleting removes the document and its chunks from retrieval.
    resp = client.delete(f"/api/v1/documents/{doc['id']}", headers=engineer)
    assert resp.status_code == 200
    assert resp.json()["deleted"] is True
    assert client.get(f"/api/v1/documents/{doc['id']}/status",
                      headers=engineer).status_code == 404
    resp = client.post("/api/v1/ai/chat", headers=tech,
                       json={"question": f"What is the {unique} procedure?"})
    assert resp.json()["insufficient_evidence"] is True


def test_document_upload_txt_and_md(engineer):
    unique = f"uploadterm{uuid.uuid4().hex[:8]}"
    resp = client.post(
        "/api/v1/documents/upload", headers=engineer,
        files={"file": ("notes.txt",
                        f"The {unique} checklist covers daily rounds.",
                        "text/plain")},
        data={"title": "Daily Rounds Notes", "equipment_id": "EQ-1002"})
    assert resp.status_code == 201, resp.text
    assert resp.json()["status"] == "completed"
    assert resp.json()["title"] == "Daily Rounds Notes"

    resp = client.post(
        "/api/v1/documents/upload", headers=engineer,
        files={"file": ("guide.md", "# Guide\nSome markdown content.",
                        "text/markdown")})
    assert resp.status_code == 201

    resp = client.post(
        "/api/v1/documents/upload", headers=engineer,
        files={"file": ("evil.pdf", b"%PDF-1.4 fake", "application/pdf")})
    assert resp.status_code == 422


def test_technician_document_write_forbidden(tech):
    resp = client.post("/api/v1/documents", headers=tech,
                       json={"title": "Nope", "text": "Technicians cannot."})
    assert resp.status_code == 403
    assert resp.json()["error"]["code"] == "forbidden"

    resp = client.post(
        "/api/v1/documents/upload", headers=tech,
        files={"file": ("notes.txt", "hello", "text/plain")})
    assert resp.status_code == 403

    resp = client.delete("/api/v1/documents/doc-pump-manual", headers=tech)
    assert resp.status_code == 403
    # Document still exists.
    assert client.get("/api/v1/documents/doc-pump-manual/status",
                      headers=tech).status_code == 200


def test_manager_can_create_document(manager):
    resp = client.post("/api/v1/documents", headers=manager,
                       json={"title": "Manager Note",
                             "text": "A short manager-authored note about "
                                     "shift handover rounds."})
    assert resp.status_code == 201
    assert resp.json()["status"] == "completed"
