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


# ------------------------------------------------- free-tier LLM (mocked)

import main as main_module


def _llm_env(monkeypatch, order="gemini,groq"):
    monkeypatch.setenv("GEMINI_API_KEY", "test-gemini-key")
    monkeypatch.setenv("GROQ_API_KEY", "test-groq-key")
    monkeypatch.setenv("LLM_PROVIDER_ORDER", order)
    monkeypatch.delenv("LLM_PROVIDER", raising=False)


def test_llm_gemini_primary_with_validated_citations(tech, monkeypatch):
    _llm_env(monkeypatch)
    calls = []

    def fake_gemini(system, user):
        calls.append(("gemini", system, user))
        assert "Centrifugal Pump Operations Manual p.12" in user
        return {"text": "Cavitation is caused by low inlet pressure "
                        "[Centrifugal Pump Operations Manual p.12]. "
                        "Fake cite [Invented Manual p.99] must be stripped.",
                "model": "gemini-2.0-flash",
                "usage": {"prompt_tokens": 100, "completion_tokens": 20,
                          "total_tokens": 120}}

    def fake_groq(system, user):
        raise AssertionError("groq must not be called when gemini succeeds")

    monkeypatch.setattr(main_module, "call_gemini", fake_gemini)
    monkeypatch.setattr(main_module, "call_groq", fake_groq)
    resp = client.post("/api/v1/ai/chat", headers=tech,
                       json={"question": "What causes pump cavitation?",
                             "equipment_id": "EQ-1001"})
    body = resp.json()
    assert body["insufficient_evidence"] is False
    assert "[Centrifugal Pump Operations Manual p.12]" in body["answer"]
    assert "Invented Manual" not in body["answer"]
    assert body["citations"][0]["page"] == 12
    llm = body["llm"]
    assert llm["provider"] == "gemini"
    assert llm["model"] == "gemini-2.0-flash"
    assert llm["usage"]["total_tokens"] == 120
    assert llm["latency_ms"] is not None
    assert llm["attempted_providers"] == ["gemini"]
    assert llm["fallback_reason"] is None
    assert len(calls) == 1


def test_llm_falls_back_gemini_to_groq(tech, monkeypatch):
    _llm_env(monkeypatch)

    def fake_gemini(system, user):
        raise main_module.LLMError("gemini: HTTPStatusError: 429 rate limit")

    def fake_groq(system, user):
        return {"text": "Check the suction strainer and liquid level "
                        "[Centrifugal Pump Operations Manual p.12].",
                "model": "llama-3.3-70b-versatile",
                "usage": {"prompt_tokens": 90, "completion_tokens": 15,
                          "total_tokens": 105}}

    monkeypatch.setattr(main_module, "call_gemini", fake_gemini)
    monkeypatch.setattr(main_module, "call_groq", fake_groq)
    resp = client.post("/api/v1/ai/chat", headers=tech,
                       json={"question": "What causes pump cavitation?",
                             "equipment_id": "EQ-1001"})
    body = resp.json()
    assert "suction strainer" in body["answer"]
    llm = body["llm"]
    assert llm["provider"] == "groq"
    assert llm["model"] == "llama-3.3-70b-versatile"
    assert llm["attempted_providers"] == ["gemini", "groq"]
    assert "429" in llm["fallback_reason"]


def test_llm_all_providers_fail_extractive_fallback(tech, monkeypatch):
    _llm_env(monkeypatch)

    def boom(provider):
        def _call(system, user):
            raise main_module.LLMError(f"{provider}: timeout")
        return _call

    monkeypatch.setattr(main_module, "call_gemini", boom("gemini"))
    monkeypatch.setattr(main_module, "call_groq", boom("groq"))
    resp = client.post("/api/v1/ai/chat", headers=tech,
                       json={"question": "What causes pump cavitation?",
                             "equipment_id": "EQ-1001"})
    body = resp.json()
    assert body["insufficient_evidence"] is False
    # Extractive answer quotes the manual and notes the outage.
    assert body["citations"][0]["excerpt"] in body["answer"]
    assert "quoted directly from the manual" in body["answer"]
    llm = body["llm"]
    assert llm["provider"] == "extractive"
    assert llm["attempted_providers"] == ["gemini", "groq"]
    assert "gemini: timeout" in llm["fallback_reason"]
    assert "groq: timeout" in llm["fallback_reason"]


def test_llm_not_called_on_insufficient_evidence(tech, monkeypatch):
    _llm_env(monkeypatch)

    def forbidden(system, user):
        raise AssertionError("LLM must not be called without evidence")

    monkeypatch.setattr(main_module, "call_gemini", forbidden)
    monkeypatch.setattr(main_module, "call_groq", forbidden)
    resp = client.post(
        "/api/v1/ai/chat", headers=tech,
        json={"question": "How do I calibrate the quantum flux capacitor "
                          "on the warp drive?"})
    body = resp.json()
    assert body["insufficient_evidence"] is True
    assert body["citations"] == []
    assert body["llm"]["provider"] is None
    assert body["llm"]["attempted_providers"] == []


def test_llm_provider_order_and_none_override(tech, monkeypatch):
    # Reversed order: Groq first.
    _llm_env(monkeypatch, order="groq,gemini")
    monkeypatch.setattr(
        main_module, "call_groq",
        lambda s, u: {"text": "Groq answer "
                              "[Centrifugal Pump Operations Manual p.12].",
                      "model": "llama-3.3-70b-versatile", "usage": None})
    monkeypatch.setattr(
        main_module, "call_gemini",
        lambda s, u: (_ for _ in ()).throw(AssertionError("gemini called")))
    resp = client.post("/api/v1/ai/chat", headers=tech,
                       json={"question": "What causes pump cavitation?",
                             "equipment_id": "EQ-1001"})
    assert resp.json()["llm"]["provider"] == "groq"

    # LLM_PROVIDER=none forces extractive even with keys present.
    monkeypatch.setenv("LLM_PROVIDER", "none")
    resp = client.post("/api/v1/ai/chat", headers=tech,
                       json={"question": "What causes pump cavitation?",
                             "equipment_id": "EQ-1001"})
    body = resp.json()
    assert body["llm"]["provider"] == "extractive"
    assert body["citations"][0]["excerpt"] in body["answer"]


def test_llm_missing_citation_gets_sources_appended(tech, monkeypatch):
    _llm_env(monkeypatch)
    monkeypatch.setattr(
        main_module, "call_gemini",
        lambda s, u: {"text": "Cavitation damages the impeller.",
                      "model": "gemini-2.0-flash", "usage": None})
    resp = client.post("/api/v1/ai/chat", headers=tech,
                       json={"question": "What causes pump cavitation?",
                             "equipment_id": "EQ-1001"})
    answer = resp.json()["answer"]
    assert "Sources:" in answer
    assert "[Centrifugal Pump Operations Manual p.12]" in answer


# ---------------------------------------------- PDF / DOCX ingestion

def _make_pdf(pages_text):
    """Build a minimal multi-page PDF with extractable text."""
    objects = []
    # 1 catalog, 2 pages, 3 font; then per page: page obj + content obj
    page_ids = [4 + i * 2 for i in range(len(pages_text))]
    kids = " ".join(f"{pid} 0 R" for pid in page_ids)
    objects.append(b"<< /Type /Catalog /Pages 2 0 R >>")
    objects.append(f"<< /Type /Pages /Kids [{kids}] "
                   f"/Count {len(pages_text)} >>".encode())
    objects.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    for i, text in enumerate(pages_text):
        content_id = page_ids[i] + 1
        objects.append(
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            f"/Contents {content_id} 0 R "
            f"/Resources << /Font << /F1 3 0 R >> >> >>".encode())
        escaped = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        stream = f"BT /F1 12 Tf 72 720 Td ({escaped}) Tj ET".encode()
        objects.append(b"<< /Length " + str(len(stream)).encode()
                       + b" >>\nstream\n" + stream + b"\nendstream")
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for i, obj in enumerate(objects, start=1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n".encode() + obj + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n".encode()
    out += b"0000000000 65535 f \n"
    for off in offsets:
        out += f"{off:010d} 00000 n \n".encode()
    out += (f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\n"
            f"startxref\n{xref}\n%%EOF").encode()
    return bytes(out)


def test_pdf_upload_preserves_page_numbers(engineer, tech):
    unique = f"pdfterm{uuid.uuid4().hex[:8]}"
    pdf = _make_pdf([
        "Pump manual introduction and general safety notes for operators.",
        f"The {unique} inspection checks the coupling guard and records "
        f"the {unique} reading before restart.",
    ])
    resp = client.post(
        "/api/v1/documents/upload", headers=engineer,
        files={"file": ("pump-manual.pdf", pdf, "application/pdf")},
        data={"title": "Uploaded Pump Manual", "equipment_id": "EQ-1001"})
    assert resp.status_code == 201, resp.text
    assert resp.json()["chunk_count"] >= 2

    resp = client.post("/api/v1/ai/chat", headers=tech,
                       json={"question": f"What is the {unique} inspection?",
                             "equipment_id": "EQ-1001"})
    body = resp.json()
    assert body["insufficient_evidence"] is False
    citation = next(c for c in body["citations"]
                    if c["document"] == "Uploaded Pump Manual")
    assert citation["page"] == 2  # real PDF page preserved


def test_docx_upload_ingestion_and_retrieval(engineer, tech):
    import io as _io
    from docx import Document

    unique = f"docxterm{uuid.uuid4().hex[:8]}"
    document = Document()
    document.add_heading("Compressor Guide", level=1)
    document.add_paragraph(
        f"The {unique} procedure drains condensate and records the "
        f"{unique} value in the shift log.")
    buffer = _io.BytesIO()
    document.save(buffer)

    resp = client.post(
        "/api/v1/documents/upload", headers=engineer,
        files={"file": ("compressor-guide.docx", buffer.getvalue(),
                        "application/vnd.openxmlformats-officedocument."
                        "wordprocessingml.document")},
        data={"title": "Uploaded Compressor Guide",
              "equipment_id": "EQ-1002"})
    assert resp.status_code == 201, resp.text

    resp = client.post("/api/v1/ai/chat", headers=tech,
                       json={"question": f"What is the {unique} procedure?",
                             "equipment_id": "EQ-1002"})
    body = resp.json()
    assert body["insufficient_evidence"] is False
    assert any(c["document"] == "Uploaded Compressor Guide"
               for c in body["citations"])


def test_upload_validation(engineer, tech):
    # Unsupported type
    resp = client.post(
        "/api/v1/documents/upload", headers=engineer,
        files={"file": ("evil.exe", b"MZ fake", "application/octet-stream")})
    assert resp.status_code == 422
    # Corrupt PDF / DOCX
    for name, data in (("bad.pdf", b"%PDF-1.4 not really a pdf"),
                       ("bad.docx", b"not a zip at all")):
        resp = client.post("/api/v1/documents/upload", headers=engineer,
                           files={"file": (name, data, "application/octet-stream")})
        assert resp.status_code == 422, name
    # Empty file
    resp = client.post("/api/v1/documents/upload", headers=engineer,
                       files={"file": ("empty.txt", b"", "text/plain")})
    assert resp.status_code == 422
    # Oversized file (>10 MB)
    resp = client.post(
        "/api/v1/documents/upload", headers=engineer,
        files={"file": ("big.txt", b"x" * (10 * 1024 * 1024 + 1),
                        "text/plain")})
    assert resp.status_code == 422
    # Technician still role-gated for PDF
    resp = client.post(
        "/api/v1/documents/upload", headers=tech,
        files={"file": ("manual.pdf", _make_pdf(["Hello pump."]),
                        "application/pdf")})
    assert resp.status_code == 403
