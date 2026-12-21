"""
FieldIQ backend — AI field-ops assistant for industrial maintenance.

Single-file FastAPI app with an in-memory store and synthetic seed data.
No external services, no real data. Retrieval is keyword / BM25-ish over
document chunks scoped to the caller's organisation; answers are
extractive (built only from retrieved chunk text) with citations.
"""

from __future__ import annotations

import hashlib
import math
import re
import secrets
import uuid
from collections import Counter
from datetime import datetime, timezone
from typing import Any, Optional

from fastapi import (
    Depends,
    FastAPI,
    File,
    Form,
    Header,
    HTTPException,
    Request,
    UploadFile,
)
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

# --------------------------------------------------------------------------
# Constants
# --------------------------------------------------------------------------

ROLES = {"technician", "engineer", "manager"}
DOCUMENT_WRITER_ROLES = {"engineer", "manager"}
WORK_ORDER_STATUSES = [
    "Open",
    "In Progress",
    "Waiting for Approval",
    "Completed",
    "Cancelled",
]
WORK_ORDER_PRIORITIES = ["Low", "Medium", "High", "Critical"]

# Terms that always trigger a safety warning in AI chat.
HIGH_RISK_TERMS = [
    "lockout",
    "tagout",
    "lock out",
    "electrical",
    "high voltage",
    "arc flash",
    "pressure",
    "pressurised",
    "pressurized",
    "bypass interlock",
    "bypass the interlock",
    "interlock",
    "confined space",
    "chemical",
    "steam",
    "hot work",
    "energised",
    "energized",
    "live wire",
    "guard removal",
    "remove the guard",
]

SAFETY_WARNING = (
    "Safety warning: this involves a high-risk activity. Follow approved "
    "site procedures and lockout/tagout requirements, and involve qualified "
    "personnel before proceeding. Never bypass safety interlocks or guards. "
    "If you are unsure, stop and escalate to your supervisor."
)

STOPWORDS = {
    "a", "an", "the", "is", "are", "was", "were", "be", "been", "being",
    "what", "why", "how", "when", "where", "which", "who", "whom",
    "do", "does", "did", "can", "could", "should", "would", "will",
    "i", "you", "we", "they", "it", "its", "this", "that", "these",
    "those", "of", "on", "in", "at", "to", "for", "with", "and", "or",
    "if", "then", "than", "from", "by", "about", "into", "my", "our",
    "your", "me", "us", "please", "tell", "explain", "describe",
}


# --------------------------------------------------------------------------
# Password hashing (sha256 + per-user salt)
# --------------------------------------------------------------------------

def hash_password(password: str, salt: str) -> str:
    return hashlib.sha256(f"{salt}:{password}".encode("utf-8")).hexdigest()


def make_user(user_id, email, password, name, role, org_id):
    salt = secrets.token_hex(16)
    return {
        "id": user_id,
        "email": email,
        "name": name,
        "role": role,
        "org_id": org_id,
        "salt": salt,
        "password_hash": hash_password(password, salt),
    }


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def new_id(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:12]}"


# --------------------------------------------------------------------------
# Chunking (~500 chars, page-aware via form-feed page breaks)
# --------------------------------------------------------------------------

def chunk_text(text: str, max_chars: int = 500) -> list[dict[str, Any]]:
    """Split text into ~500-char chunks. Form feeds (\\f) mark page breaks."""
    chunks: list[dict[str, Any]] = []
    pages = text.split("\f")
    for page_idx, page_text in enumerate(pages, start=1):
        # Split into sentences / lines, then pack greedily.
        pieces = re.split(r"(?<=[.!?])\s+|\n{2,}", page_text.strip())
        current = ""
        for piece in pieces:
            piece = piece.strip()
            if not piece:
                continue
            # Hard-split any single piece longer than the limit.
            while len(piece) > max_chars:
                if current:
                    chunks.append({"page": page_idx, "text": current})
                    current = ""
                chunks.append({"page": page_idx, "text": piece[:max_chars]})
                piece = piece[max_chars:].strip()
            if not piece:
                continue
            if current and len(current) + 1 + len(piece) > max_chars:
                chunks.append({"page": page_idx, "text": current})
                current = piece
            else:
                current = f"{current} {piece}".strip()
        if current:
            chunks.append({"page": page_idx, "text": current})
    return chunks


# --------------------------------------------------------------------------
# In-memory store + synthetic seed data
# --------------------------------------------------------------------------

class Store:
    def __init__(self) -> None:
        self.orgs: dict[str, dict] = {}
        self.users_by_email: dict[str, dict] = {}
        self.users_by_id: dict[str, dict] = {}
        self.tokens: dict[str, str] = {}  # bearer token -> user id
        self.equipment: dict[str, dict] = {}
        self.documents: dict[str, dict] = {}
        self.chunks: dict[str, dict] = {}
        self.work_orders: dict[str, dict] = {}
        self.feedback: dict[str, dict] = {}
        self.idempotency: dict[str, str] = {}  # scoped key -> work order id
        self.history: dict[str, list[dict]] = {}
        self._wo_counter = 1000

    def next_work_order_id(self) -> str:
        self._wo_counter += 1
        return f"WO-{self._wo_counter}"


store = Store()


def _add_document(doc_id, org_id, title, equipment_id, created_by, seeded_chunks):
    """seeded_chunks: list of (page, text)."""
    chunk_ids = []
    for i, (page, text) in enumerate(seeded_chunks):
        cid = f"chunk-{doc_id}-{i + 1}"
        store.chunks[cid] = {
            "id": cid,
            "document_id": doc_id,
            "document_title": title,
            "org_id": org_id,
            "equipment_id": equipment_id,
            "page": page,
            "chunk_index": i,
            "text": text,
        }
        chunk_ids.append(cid)
    store.documents[doc_id] = {
        "id": doc_id,
        "title": title,
        "org_id": org_id,
        "equipment_id": equipment_id,
        "status": "completed",
        "chunk_count": len(chunk_ids),
        "chunk_ids": chunk_ids,
        "created_by": created_by,
        "created_at": now_iso(),
    }


def seed() -> None:
    store.orgs = {
        "org-1": {"id": "org-1", "name": "Acme Industrial (demo)"},
        "org-2": {"id": "org-2", "name": "Other Org (demo)"},
    }

    users = [
        make_user("user-tech-1", "tech@fieldiq.demo", "tech1234",
                  "Demo Technician", "technician", "org-1"),
        make_user("user-eng-1", "engineer@fieldiq.demo", "eng1234",
                  "Demo Engineer", "engineer", "org-1"),
        make_user("user-mgr-1", "manager@fieldiq.demo", "mgr1234",
                  "Demo Manager", "manager", "org-1"),
        make_user("user-other-1", "other@fieldiq.demo", "other1234",
                  "Other Org Technician", "technician", "org-2"),
    ]
    for u in users:
        store.users_by_email[u["email"]] = u
        store.users_by_id[u["id"]] = u

    equipment = [
        {
            "id": "EQ-1001",
            "org_id": "org-1",
            "name": "Centrifugal Pump P-101",
            "type": "Centrifugal Pump",
            "qr_code": "QR-EQ-1001",
            "location": "Pump House A, Bay 1",
            "status": "Operational",
            "manufacturer": "Synthetic Pump Co",
            "model": "CP-200",
            "serial_number": "SN-DEMO-1001",
            "description": "Process water centrifugal pump (synthetic demo asset).",
        },
        {
            "id": "EQ-1002",
            "org_id": "org-1",
            "name": "Air Compressor C-201",
            "type": "Air Compressor",
            "qr_code": "QR-EQ-1002",
            "location": "Utility Building, Bay 3",
            "status": "Operational",
            "manufacturer": "Synthetic Air Systems",
            "model": "AC-450",
            "serial_number": "SN-DEMO-1002",
            "description": "Rotary screw air compressor (synthetic demo asset).",
        },
        {
            "id": "EQ-2001",
            "org_id": "org-2",
            "name": "Other Org Pump P-901",
            "type": "Centrifugal Pump",
            "qr_code": "QR-EQ-2001",
            "location": "Other Org Site, Bay 9",
            "status": "Operational",
            "manufacturer": "Synthetic Pump Co",
            "model": "CP-900",
            "serial_number": "SN-DEMO-2001",
            "description": "Synthetic asset belonging to the second demo org.",
        },
    ]
    for eq in equipment:
        store.equipment[eq["id"]] = eq
        store.history[eq["id"]] = []

    store.history["EQ-1001"] = [
        {
            "id": "hist-1001-1",
            "equipment_id": "EQ-1001",
            "date": "2026-11-02T09:00:00+00:00",
            "type": "inspection",
            "title": "Quarterly inspection completed",
            "description": "Vibration within limits; mechanical seal showed no visible leakage.",
            "performed_by": "Demo Technician",
        },
        {
            "id": "hist-1001-2",
            "equipment_id": "EQ-1001",
            "date": "2026-12-01T10:30:00+00:00",
            "type": "maintenance",
            "title": "Suction strainer cleaned",
            "description": "Cleaned suction strainer after a low-flow report; flow returned to normal.",
            "performed_by": "Demo Engineer",
        },
    ]
    store.history["EQ-1002"] = [
        {
            "id": "hist-1002-1",
            "equipment_id": "EQ-1002",
            "date": "2026-11-15T08:00:00+00:00",
            "type": "maintenance",
            "title": "Air filter replaced",
            "description": "Replaced inlet air filter and checked oil level.",
            "performed_by": "Demo Technician",
        },
    ]
    store.history["EQ-2001"] = [
        {
            "id": "hist-2001-1",
            "equipment_id": "EQ-2001",
            "date": "2026-11-20T08:00:00+00:00",
            "type": "inspection",
            "title": "Other org inspection",
            "description": "Synthetic history entry for the second demo org.",
            "performed_by": "Other Org Technician",
        },
    ]

    _add_document(
        "doc-pump-manual", "org-1", "Centrifugal Pump Operations Manual",
        "EQ-1001", "user-eng-1",
        [
            (5, "Before starting the centrifugal pump, confirm the suction "
                "valve is fully open, the casing is primed and vented, and "
                "the discharge valve position matches the approved startup "
                "procedure for Pump P-101."),
            (12, "Pump cavitation occurs when the inlet pressure falls below "
                 "the vapour pressure of the liquid, forming vapour bubbles "
                 "that collapse inside the impeller. Symptoms of cavitation "
                 "include a rattling or gravel-like noise, increased "
                 "vibration, reduced flow, and pitting damage on the "
                 "impeller. Common causes are a blocked suction strainer, "
                 "low liquid level in the suction tank, a partially closed "
                 "suction valve, and insufficient net positive suction head "
                 "(NPSH). To investigate cavitation, check the suction "
                 "strainer, confirm the liquid level, verify the suction "
                 "valve is fully open, and compare suction pressure against "
                 "the pump curve."),
            (18, "Mechanical seal inspection: inspect the mechanical seal "
                 "for visible leakage at the seal gland, check the seal "
                 "flush plan is flowing, and look for scoring or heat "
                 "discolouration on the seal faces. A healthy seal may show "
                 "a slight dampness but no steady drip. If leakage exceeds "
                 "the limit in the seal datasheet, plan a seal replacement "
                 "and raise a work order. Record seal condition in the "
                 "equipment history after every inspection."),
        ],
    )
    _add_document(
        "doc-compressor-manual", "org-1", "Air Compressor Service Manual",
        "EQ-1002", "user-eng-1",
        [
            (9, "Compressor overheating: if the air compressor discharge "
                "temperature rises above the normal range, common causes "
                "include a blocked or dirty cooler, low oil level, a clogged "
                "inlet air filter, high ambient temperature, and poor "
                "ventilation around the compressor. To investigate "
                "overheating, check the oil level, inspect and clean the "
                "cooler, replace the inlet filter if it is clogged, and "
                "confirm ventilation fans are running. If the temperature "
                "keeps rising, shut the compressor down following the "
                "approved procedure and raise a work order."),
            (14, "Routine compressor checks: record discharge pressure and "
                 "temperature each shift, drain condensate from the receiver, "
                 "and listen for abnormal noise from the airend."),
        ],
    )
    _add_document(
        "doc-safety-procedures", "org-1", "Site Safety Procedures",
        None, "user-mgr-1",
        [
            (3, "Lockout/tagout safety: before working on rotating equipment "
                "or electrical systems, isolate all energy sources, apply "
                "personal locks and tags, and verify zero energy by testing "
                "for absence of voltage and pressure. Only qualified "
                "personnel may perform lockout/tagout. Never bypass a safety "
                "interlock or remove a guard while equipment is energised; "
                "bypassing an interlock is prohibited and must be escalated "
                "to a supervisor. Follow the approved site lockout procedure "
                "for the specific equipment."),
        ],
    )
    _add_document(
        "doc-other-org-manual", "org-2", "Other Org Pump Manual",
        "EQ-2001", "user-other-1",
        [
            (7, "Other org confidential note: the otherorgsecret calibration "
                "value for Pump P-901 is recorded only in the other org "
                "manual and must not be visible to any other organisation."),
        ],
    )

    seed_work_orders = [
        {
            "id": "WO-1001",
            "org_id": "org-1",
            "title": "Inspect mechanical seal on Pump P-101",
            "description": "Check seal gland for leakage per manual page 18.",
            "equipment_id": "EQ-1001",
            "status": "Open",
            "priority": "Medium",
            "assigned_to": "tech@fieldiq.demo",
            "created_by": "engineer@fieldiq.demo",
            "created_at": now_iso(),
            "updated_at": now_iso(),
        },
        {
            "id": "WO-1002",
            "org_id": "org-1",
            "title": "Clean compressor cooler",
            "description": "Discharge temperature trending high; clean cooler and check oil.",
            "equipment_id": "EQ-1002",
            "status": "In Progress",
            "priority": "High",
            "assigned_to": "tech@fieldiq.demo",
            "created_by": "manager@fieldiq.demo",
            "created_at": now_iso(),
            "updated_at": now_iso(),
        },
        {
            "id": "WO-2001",
            "org_id": "org-2",
            "title": "Other org work order",
            "description": "Synthetic work order for the second demo org.",
            "equipment_id": "EQ-2001",
            "status": "Open",
            "priority": "Low",
            "assigned_to": "other@fieldiq.demo",
            "created_by": "other@fieldiq.demo",
            "created_at": now_iso(),
            "updated_at": now_iso(),
        },
    ]
    for wo in seed_work_orders:
        store.work_orders[wo["id"]] = wo
    store._wo_counter = 2001


seed()


# --------------------------------------------------------------------------
# App, middleware, error envelope
# --------------------------------------------------------------------------

app = FastAPI(title="FieldIQ API", version="0.1.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def request_id_middleware(request: Request, call_next):
    request_id = request.headers.get("X-Request-Id") or str(uuid.uuid4())
    request.state.request_id = request_id
    response = await call_next(request)
    response.headers["X-Request-Id"] = request_id
    return response


def error_body(request: Request, code: str, message: str) -> dict:
    return {
        "error": {"code": code, "message": message},
        "request_id": getattr(request.state, "request_id", None)
        or request.headers.get("X-Request-Id")
        or str(uuid.uuid4()),
    }


@app.exception_handler(HTTPException)
async def http_exception_handler(request: Request, exc: HTTPException):
    detail = exc.detail
    if isinstance(detail, dict) and "code" in detail:
        code, message = detail["code"], detail.get("message", str(detail))
    else:
        code = {
            400: "bad_request",
            401: "unauthorized",
            403: "forbidden",
            404: "not_found",
            409: "conflict",
            422: "validation_error",
        }.get(exc.status_code, "error")
        message = str(detail)
    return JSONResponse(
        status_code=exc.status_code,
        content=error_body(request, code, message),
        headers=getattr(exc, "headers", None) or {},
    )


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request: Request, exc: RequestValidationError):
    messages = []
    for err in exc.errors():
        loc = ".".join(str(p) for p in err.get("loc", []) if p != "body")
        messages.append(f"{loc}: {err.get('msg', 'invalid')}" if loc else err.get("msg", "invalid"))
    return JSONResponse(
        status_code=422,
        content=error_body(request, "validation_error", "; ".join(messages) or "Validation error"),
    )


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception):
    return JSONResponse(
        status_code=500,
        content=error_body(request, "internal_error", "Internal server error"),
    )


def fail(status: int, code: str, message: str) -> HTTPException:
    return HTTPException(status_code=status, detail={"code": code, "message": message})


# --------------------------------------------------------------------------
# Auth
# --------------------------------------------------------------------------

def public_user(user: dict) -> dict:
    return {
        "id": user["id"],
        "email": user["email"],
        "name": user["name"],
        "role": user["role"],
        "org_id": user["org_id"],
        "org_name": store.orgs.get(user["org_id"], {}).get("name"),
    }


def current_user(authorization: Optional[str] = Header(default=None)) -> dict:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise fail(401, "unauthorized", "Missing or invalid Authorization header")
    token = authorization[7:].strip()
    user_id = store.tokens.get(token)
    if not user_id or user_id not in store.users_by_id:
        raise fail(401, "unauthorized", "Invalid or expired token")
    return store.users_by_id[user_id]


def require_document_writer(user: dict) -> None:
    if user["role"] not in DOCUMENT_WRITER_ROLES:
        raise fail(
            403, "forbidden",
            "Only engineers and managers can manage documents",
        )


class LoginRequest(BaseModel):
    email: str
    password: str


# --------------------------------------------------------------------------
# Request models
# --------------------------------------------------------------------------

class DocumentCreate(BaseModel):
    title: str = Field(min_length=1)
    text: str = Field(min_length=1)
    equipment_id: Optional[str] = None


class ChatRequest(BaseModel):
    question: str = Field(min_length=1)
    equipment_id: Optional[str] = None


class FeedbackRequest(BaseModel):
    model_config = ConfigDict(extra="allow")
    rating: Optional[Any] = None
    helpful: Optional[bool] = None
    comment: Optional[str] = None
    question: Optional[str] = None
    answer: Optional[str] = None
    message_id: Optional[str] = None


class WorkOrderCreate(BaseModel):
    model_config = ConfigDict(extra="allow")
    title: str = Field(min_length=1)
    description: Optional[str] = ""
    equipment_id: Optional[str] = None
    priority: Optional[str] = "Medium"
    status: Optional[str] = "Open"
    assigned_to: Optional[str] = None


class WorkOrderPatch(BaseModel):
    model_config = ConfigDict(extra="allow")
    title: Optional[str] = None
    description: Optional[str] = None
    equipment_id: Optional[str] = None
    priority: Optional[str] = None
    status: Optional[str] = None
    assigned_to: Optional[str] = None


# --------------------------------------------------------------------------
# Helpers: org-scoped lookups (cross-org == 404, never leak existence)
# --------------------------------------------------------------------------

def get_equipment_or_404(user: dict, equipment_id: str) -> dict:
    eq = store.equipment.get(equipment_id)
    if eq is None or eq["org_id"] != user["org_id"]:
        raise fail(404, "not_found", "Equipment not found")
    return eq


def get_document_or_404(user: dict, document_id: str) -> dict:
    doc = store.documents.get(document_id)
    if doc is None or doc["org_id"] != user["org_id"]:
        raise fail(404, "not_found", "Document not found")
    return doc


def get_work_order_or_404(user: dict, work_order_id: str) -> dict:
    wo = store.work_orders.get(work_order_id)
    if wo is None or wo["org_id"] != user["org_id"]:
        raise fail(404, "not_found", "Work order not found")
    return wo


def public_equipment(eq: dict) -> dict:
    return {k: v for k, v in eq.items() if k != "org_id"} | {"org_id": eq["org_id"]}


def public_document(doc: dict) -> dict:
    return {
        "id": doc["id"],
        "title": doc["title"],
        "equipment_id": doc["equipment_id"],
        "org_id": doc["org_id"],
        "status": doc["status"],
        "chunk_count": doc["chunk_count"],
        "created_by": doc["created_by"],
        "created_at": doc["created_at"],
    }


def public_work_order(wo: dict) -> dict:
    return dict(wo)


def normalise_choice(value: Optional[str], allowed: list[str], field: str) -> str:
    if value is None:
        raise fail(422, "validation_error", f"{field} is required")
    for option in allowed:
        if option.lower() == str(value).strip().lower():
            return option
    raise fail(
        422, "validation_error",
        f"Invalid {field}: {value!r}. Must be one of: {', '.join(allowed)}",
    )


def ingest_document(user: dict, title: str, text: str,
                    equipment_id: Optional[str]) -> dict:
    if equipment_id:
        get_equipment_or_404(user, equipment_id)
    if not text or not text.strip():
        raise fail(422, "validation_error", "Document text must not be empty")
    doc_id = new_id("doc")
    pieces = chunk_text(text)
    if not pieces:
        raise fail(422, "validation_error", "Document text must not be empty")
    _add_document(
        doc_id, user["org_id"], title, equipment_id, user["id"],
        [(p["page"], p["text"]) for p in pieces],
    )
    return store.documents[doc_id]


# --------------------------------------------------------------------------
# Health
# --------------------------------------------------------------------------

@app.get("/health")
@app.get("/api/v1/health")
def health():
    return {"status": "ok", "service": "FieldIQ", "version": "0.1.0"}


# --------------------------------------------------------------------------
# Auth endpoints
# --------------------------------------------------------------------------

@app.post("/api/v1/auth/login")
def login(payload: LoginRequest):
    user = store.users_by_email.get(payload.email.strip().lower())
    if user is None or not secrets.compare_digest(
        hash_password(payload.password, user["salt"]), user["password_hash"]
    ):
        raise fail(401, "invalid_credentials", "Invalid email or password")
    token = secrets.token_urlsafe(32)
    store.tokens[token] = user["id"]
    return {
        "access_token": token,
        "token": token,
        "token_type": "bearer",
        "user": public_user(user),
    }


@app.get("/api/v1/auth/me")
def me(user: dict = Depends(current_user)):
    return public_user(user)


@app.post("/api/v1/auth/logout")
def logout(authorization: Optional[str] = Header(default=None),
           user: dict = Depends(current_user)):
    if authorization and authorization.lower().startswith("bearer "):
        store.tokens.pop(authorization[7:].strip(), None)
    return {"status": "logged_out", "user_id": user["id"]}


# --------------------------------------------------------------------------
# Equipment
# --------------------------------------------------------------------------

@app.get("/api/v1/equipment")
def list_equipment(q: Optional[str] = None, user: dict = Depends(current_user)):
    items = [eq for eq in store.equipment.values() if eq["org_id"] == user["org_id"]]
    if q:
        needle = q.strip().lower()
        items = [
            eq for eq in items
            if needle in " ".join(
                str(eq.get(f, "")) for f in
                ("id", "name", "type", "location", "qr_code", "manufacturer",
                 "model", "status", "description")
            ).lower()
        ]
    items.sort(key=lambda e: e["id"])
    return {"items": [public_equipment(e) for e in items], "total": len(items)}


@app.get("/api/v1/equipment/qr/{code}")
def equipment_by_qr(code: str, user: dict = Depends(current_user)):
    needle = code.strip().lower()
    for eq in store.equipment.values():
        if eq["org_id"] != user["org_id"]:
            continue
        if needle in {eq["qr_code"].lower(), eq["id"].lower()}:
            return public_equipment(eq)
    raise fail(404, "not_found", "Equipment not found for QR code")


@app.get("/api/v1/equipment/{equipment_id}")
def get_equipment(equipment_id: str, user: dict = Depends(current_user)):
    return public_equipment(get_equipment_or_404(user, equipment_id))


@app.get("/api/v1/equipment/{equipment_id}/history")
def equipment_history(equipment_id: str, user: dict = Depends(current_user)):
    eq = get_equipment_or_404(user, equipment_id)
    history = sorted(
        store.history.get(eq["id"], []), key=lambda h: h["date"], reverse=True
    )
    return {
        "equipment_id": eq["id"],
        "history": history,
        "items": history,
        "total": len(history),
    }


# --------------------------------------------------------------------------
# Documents
# --------------------------------------------------------------------------

@app.post("/api/v1/documents", status_code=201)
def create_document(payload: DocumentCreate, user: dict = Depends(current_user)):
    require_document_writer(user)
    doc = ingest_document(user, payload.title.strip(), payload.text,
                          payload.equipment_id)
    return public_document(doc)


@app.post("/api/v1/documents/upload", status_code=201)
async def upload_document(
    file: UploadFile = File(...),
    title: Optional[str] = Form(default=None),
    equipment_id: Optional[str] = Form(default=None),
    user: dict = Depends(current_user),
):
    require_document_writer(user)
    filename = file.filename or ""
    if not filename.lower().endswith((".txt", ".md")):
        raise fail(422, "validation_error",
                   "Only .txt and .md files are supported")
    raw = await file.read()
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        text = raw.decode("utf-8", errors="replace")
    doc_title = (title or "").strip() or filename.rsplit(".", 1)[0] or filename
    doc = ingest_document(user, doc_title, text, equipment_id or None)
    return public_document(doc)


@app.get("/api/v1/documents/{document_id}/status")
def document_status(document_id: str, user: dict = Depends(current_user)):
    doc = get_document_or_404(user, document_id)
    return {
        "id": doc["id"],
        "title": doc["title"],
        "equipment_id": doc["equipment_id"],
        "status": doc["status"],
        "chunk_count": doc["chunk_count"],
    }


@app.delete("/api/v1/documents/{document_id}")
def delete_document(document_id: str, user: dict = Depends(current_user)):
    require_document_writer(user)
    doc = get_document_or_404(user, document_id)
    for cid in doc["chunk_ids"]:
        store.chunks.pop(cid, None)
    del store.documents[document_id]
    return {"id": document_id, "deleted": True, "status": "deleted"}


# --------------------------------------------------------------------------
# AI chat: BM25-ish retrieval, extractive grounded answer, citations
# --------------------------------------------------------------------------

def tokenize(text: str) -> list[str]:
    tokens = []
    for raw in re.findall(r"[a-z0-9]+", text.lower()):
        if raw in STOPWORDS or len(raw) < 2:
            continue
        # Light stemming so causes/cause, overheating/overheat match.
        token = raw
        for suffix in ("ing", "edly", "ed", "es", "s"):
            if token.endswith(suffix) and len(token) - len(suffix) >= 3:
                token = token[: -len(suffix)]
                break
        tokens.append(token)
    return tokens


def retrieve(user: dict, question: str,
             equipment_id: Optional[str], limit: int = 3) -> list[dict]:
    candidates = [
        c for c in store.chunks.values()
        if c["org_id"] == user["org_id"]
        and (equipment_id is None
             or c["equipment_id"] in (equipment_id, None))
    ]
    query_terms = tokenize(question)
    if not candidates or not query_terms:
        return []

    chunk_tokens = {c["id"]: tokenize(c["text"]) for c in candidates}
    n = len(candidates)
    avg_len = sum(len(t) for t in chunk_tokens.values()) / max(n, 1) or 1.0

    doc_freq: Counter = Counter()
    for tokens in chunk_tokens.values():
        for term in set(tokens):
            doc_freq[term] += 1

    k1, b = 1.5, 0.75
    scored = []
    for chunk in candidates:
        tokens = chunk_tokens[chunk["id"]]
        if not tokens:
            continue
        tf = Counter(tokens)
        score = 0.0
        matched = 0
        for term in set(query_terms):
            if term not in tf:
                continue
            matched += 1
            df = doc_freq[term]
            idf = math.log(1 + (n - df + 0.5) / (df + 0.5))
            denom = tf[term] + k1 * (1 - b + b * len(tokens) / avg_len)
            score += idf * (tf[term] * (k1 + 1)) / denom
        if score > 0:
            coverage = matched / len(set(query_terms))
            scored.append({**chunk, "_score": score, "_coverage": coverage,
                           "_matched": matched})

    scored.sort(key=lambda c: c["_score"], reverse=True)
    if not scored:
        return []

    top = scored[0]
    # Insufficient evidence: only a weak / incidental match.
    # A single distinctive matched term (e.g. "cavitation", "otherorgsecret")
    # is enough; generic single-term overlap on a long question is not.
    # Distinctive = the matched term occurs in only this one chunk
    # (e.g. a unique procedure name). A lone generic term such as
    # "procedure" or "pump" matching incidentally is not evidence.
    top_terms = set(tokenize(top["text"]))
    distinctive = any(
        doc_freq.get(t, 0) == 1
        for t in set(query_terms)
        if t in top_terms
    )
    if top["_score"] < 0.5 or (top["_matched"] == 1
                               and top["_coverage"] < 1.0
                               and not distinctive):
        return []

    # Keep chunks reasonably close to the top score.
    return [c for c in scored[:limit] if c["_score"] >= 0.35 * top["_score"]]


def safety_warning_for(question: str, chunks: list[dict]) -> Optional[str]:
    haystack = question.lower()
    if any(term in haystack for term in HIGH_RISK_TERMS):
        return SAFETY_WARNING
    return None


@app.post("/api/v1/ai/chat")
def ai_chat(payload: ChatRequest, user: dict = Depends(current_user)):
    question = payload.question.strip()
    if payload.equipment_id:
        get_equipment_or_404(user, payload.equipment_id)

    chunks = retrieve(user, question, payload.equipment_id)
    warning = safety_warning_for(question, chunks)

    if not chunks:
        return {
            "answer": (
                "I don't have enough evidence in the available documents "
                "to answer that. Please check the approved manual for this "
                "equipment or ask an engineer."
            ),
            "citations": [],
            "insufficient_evidence": True,
            "safety_warning": warning,
            "equipment_id": payload.equipment_id,
        }

    citations = [
        {
            "document": c["document_title"],
            "document_id": c["document_id"],
            "page": c["page"],
            "chunk_id": c["id"],
            "excerpt": c["text"],
        }
        for c in chunks
    ]
    # Extractive answer: only text taken from the retrieved chunks.
    answer_parts = [
        f"According to {c['document_title']} (page {c['page']}): {c['text']}"
        for c in chunks
    ]
    return {
        "answer": "\n\n".join(answer_parts),
        "citations": citations,
        "insufficient_evidence": False,
        "safety_warning": warning,
        "equipment_id": payload.equipment_id,
    }


@app.post("/api/v1/ai/feedback", status_code=201)
def ai_feedback(payload: FeedbackRequest, user: dict = Depends(current_user)):
    if payload.rating is not None:
        rating = payload.rating
        if isinstance(rating, (int, float)) and not isinstance(rating, bool):
            if not (1 <= rating <= 5):
                raise fail(422, "validation_error",
                           "rating must be between 1 and 5")
        elif isinstance(rating, str):
            if rating.strip().lower() not in {
                "up", "down", "positive", "negative", "helpful", "not_helpful",
                "1", "2", "3", "4", "5",
            }:
                raise fail(422, "validation_error", "Invalid rating value")
        else:
            raise fail(422, "validation_error", "Invalid rating value")
    if payload.rating is None and payload.helpful is None and not payload.comment:
        raise fail(422, "validation_error",
                   "Provide a rating, helpful flag, or comment")
    feedback_id = new_id("fb")
    record = {
        "id": feedback_id,
        "org_id": user["org_id"],
        "user_id": user["id"],
        "rating": payload.rating,
        "helpful": payload.helpful,
        "comment": payload.comment,
        "question": payload.question,
        "answer": payload.answer,
        "message_id": payload.message_id,
        "created_at": now_iso(),
    }
    store.feedback[feedback_id] = record
    return {"id": feedback_id, "status": "recorded", **{
        k: record[k] for k in ("rating", "helpful", "comment", "created_at")
    }}


# --------------------------------------------------------------------------
# Work orders
# --------------------------------------------------------------------------

@app.get("/api/v1/work-orders")
def list_work_orders(
    q: Optional[str] = None,
    status: Optional[str] = None,
    priority: Optional[str] = None,
    equipment_id: Optional[str] = None,
    user: dict = Depends(current_user),
):
    items = [wo for wo in store.work_orders.values()
             if wo["org_id"] == user["org_id"]]
    if status:
        wanted = normalise_choice(status, WORK_ORDER_STATUSES, "status")
        items = [wo for wo in items if wo["status"] == wanted]
    if priority:
        wanted_p = normalise_choice(priority, WORK_ORDER_PRIORITIES, "priority")
        items = [wo for wo in items if wo["priority"] == wanted_p]
    if equipment_id:
        get_equipment_or_404(user, equipment_id)
        items = [wo for wo in items if wo["equipment_id"] == equipment_id]
    if q:
        needle = q.strip().lower()
        items = [
            wo for wo in items
            if needle in " ".join(
                str(wo.get(f, "")) for f in
                ("id", "title", "description", "equipment_id", "assigned_to")
            ).lower()
        ]
    items.sort(key=lambda w: w["id"])
    return {"items": [public_work_order(w) for w in items], "total": len(items)}


@app.post("/api/v1/work-orders", status_code=201)
def create_work_order(
    payload: WorkOrderCreate,
    request: Request,
    user: dict = Depends(current_user),
    idempotency_key: Optional[str] = Header(default=None, alias="Idempotency-Key"),
):
    if idempotency_key:
        scoped = f"{user['org_id']}:{user['id']}:{idempotency_key}"
        existing_id = store.idempotency.get(scoped)
        if existing_id and existing_id in store.work_orders:
            return JSONResponse(
                status_code=200,
                content=public_work_order(store.work_orders[existing_id]),
            )
    else:
        scoped = None

    if payload.equipment_id:
        get_equipment_or_404(user, payload.equipment_id)
    priority = normalise_choice(payload.priority or "Medium",
                                WORK_ORDER_PRIORITIES, "priority")
    status = normalise_choice(payload.status or "Open",
                              WORK_ORDER_STATUSES, "status")
    wo = {
        "id": store.next_work_order_id(),
        "org_id": user["org_id"],
        "title": payload.title.strip(),
        "description": payload.description or "",
        "equipment_id": payload.equipment_id,
        "status": status,
        "priority": priority,
        "assigned_to": payload.assigned_to,
        "created_by": user["email"],
        "created_at": now_iso(),
        "updated_at": now_iso(),
    }
    store.work_orders[wo["id"]] = wo
    if scoped:
        store.idempotency[scoped] = wo["id"]
    return public_work_order(wo)


@app.get("/api/v1/work-orders/{work_order_id}")
def get_work_order(work_order_id: str, user: dict = Depends(current_user)):
    return public_work_order(get_work_order_or_404(user, work_order_id))


@app.patch("/api/v1/work-orders/{work_order_id}")
def patch_work_order(
    work_order_id: str,
    payload: WorkOrderPatch,
    user: dict = Depends(current_user),
):
    wo = get_work_order_or_404(user, work_order_id)
    updates = payload.model_dump(exclude_unset=True)
    if "status" in updates and updates["status"] is not None:
        wo["status"] = normalise_choice(updates["status"],
                                        WORK_ORDER_STATUSES, "status")
    if "priority" in updates and updates["priority"] is not None:
        wo["priority"] = normalise_choice(updates["priority"],
                                          WORK_ORDER_PRIORITIES, "priority")
    if "equipment_id" in updates and updates["equipment_id"]:
        get_equipment_or_404(user, updates["equipment_id"])
        wo["equipment_id"] = updates["equipment_id"]
    for field in ("title", "description", "assigned_to"):
        if field in updates and updates[field] is not None:
            if field == "title" and not str(updates[field]).strip():
                raise fail(422, "validation_error", "title must not be empty")
            wo[field] = updates[field]
    wo["updated_at"] = now_iso()
    return public_work_order(wo)
