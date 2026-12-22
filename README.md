# FieldIQ — AI Field Operations Assistant

iOS-first React Native (Expo + TypeScript) app + Python FastAPI backend for industrial equipment maintenance. Built from FieldIQ PRD v1.0 as a $0, demo-ready MVP with synthetic data only.

**Core workflow:** identify equipment (search/QR) → retrieve approved knowledge → cited troubleshooting → document the work (work orders), online or offline.

## Architecture
- `apps/mobile` — Expo app: Home / Equipment / AI Assistant / Work Orders / Profile tabs, QR scan (expo-camera) with manual fallback, conversation list/resume, tappable citations with source viewer, suggested follow-ups, work-order detail (notes, all 5 statuses, photo attachments, report draft + approve), document upload + ingestion status (engineer/manager), password reset, manager analytics, offline cache + drafts + sync queue (AsyncStorage), secure session storage. With `EXPO_PUBLIC_API_URL` set it signs in to the real API and chats against it; otherwise clearly-labelled demo/offline mode.
- `backend` — FastAPI modular monolith: auth lifecycle (login/logout/refresh rotation/password reset/me, token expiry, disabled accounts), roles (technician/engineer/manager) + manager user management, organization isolation, equipment CRUD/QR/history, document ingestion with queued/processing/completed/failed states + retry + versioning/supersede + access levels, hybrid retrieval (BM25 + local TF-IDF/hash-vector cosine + rerank; Qdrant when `QDRANT_URL` set), cited `/ai/chat` + SSE `/ai/chat/stream`, persisted conversations, suggested follow-ups, source-viewer endpoints, work orders (assignee, notes/audit trail, attachments, report drafts with human approval, create+PATCH idempotency, version-conflict protection), analytics events + summary, manager audit logs, metrics endpoint, pagination, consistent error envelope + request IDs + structured logs.

## Run mobile (free preview on iPhone)
```bash
cd apps/mobile && npm install && npx expo start
```
Scan the QR code with Expo Go. Camera QR scanning needs a physical device. Demo sign-in: tap a role button, or tech@fieldiq.demo / demo.
Optional backend: `EXPO_PUBLIC_API_URL=http://<your-lan-ip>:8000 npx expo start` — without it the app runs in clearly-labeled demo/offline mode with seeded synthetic data.

## Run backend
```bash
cd backend && python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/uvicorn main:app --port 8000   # docs at /docs
.venv/bin/python -m pytest test_main.py -v
```
Demo accounts (backend): tech@fieldiq.demo/tech1234 (technician), engineer@fieldiq.demo/eng1234, manager@fieldiq.demo/mgr1234, other@fieldiq.demo/other1234 (second org, for isolation).
Or: `docker compose up backend`

## Safety & honesty
- Retrieval runs first. No evidence → explicit insufficient-evidence response and the LLM is never called. With a free-tier LLM configured, it may only use the retrieved chunks, must cite `[Document p.page]`, and citations are validated against retrieval (invented citations are stripped). Any provider error/rate-limit/timeout falls back to the next provider, then to an extractive quoted answer. Specs/citations are never invented.
- High-risk topics (lockout/tagout, electrical, pressure, bypassing interlocks, confined space) trigger a warning to follow approved procedures and use qualified personnel. FieldIQ never operates machinery or replaces approved procedures.
- All equipment/manuals are synthetic demo data.

## MVP feature matrix vs PRD v1.0

| PRD area | Status | Notes |
|---|---|---|
| 4.1 Auth & onboarding (P0) | ✅ | Login/logout/refresh rotation/password reset/me, expiry, disabled accounts, org+role, SecureStore. Reset token returned in-band only in demo mode (no mailer at $0). |
| 4.2 Equipment (P0) | ✅ | List/search/detail/history, create/update (engineer/manager), offline cache. |
| 4.3 QR scanning (P0) | ✅ | Camera permission on entry, duplicate-scan guard, manual fallback. Needs physical device to verify camera. |
| 4.4 AI assistant (P0) | ✅ | Conversations persist/resume, equipment context, SSE streaming, citations + source viewer, feedback, follow-ups, insufficient-evidence, safety warnings. |
| 4.5 Document ingestion (P0) | ✅* | PDF/TXT/DOCX/MD, page metadata, queued/processing/completed/failed + retry, version/supersede, access filters. *Embeddings are local TF-IDF/hash vectors; Qdrant adapter activates with `QDRANT_URL`. |
| 4.6 Work orders (P0) | ✅ | CRUD, assignee, notes/audit trail, attachments (5 MB, type-validated), all 5 statuses, create+PATCH idempotency, version conflicts. |
| 4.7 Maintenance reports (P1) | ✅ | Structured draft from Completed WO (findings/actions/parts/photos/timestamps), human review + approve required. |
| 4.8 Offline mode (P0) | ✅* | Cached equipment/WOs/conversations/documents, drafts survive restart, sync queue pending/failed/synced + retry. *AsyncStorage, not Expo SQLite; conflict = version check on PATCH. |
| 7 RAG requirements | ✅* | Hybrid BM25+vector, rerank, metadata/permission filters, citation validation, eval dataset + harness (`EVAL.md`: Recall@5 1.000 / MRR 1.000 on 10 synthetic cases — small-set caveat). |
| 8 API surface | ✅ | All PRD endpoints under `/api/v1` plus documents list/retry/chunks, users, analytics, audit-logs, metrics. Pagination + request IDs + error envelope. |
| 12 Analytics/observability | ✅* | Product events, manager analytics, audit logs, `/api/v1/metrics` (latency p50/p95, provider usage/tokens/failures). *In-process substitutes for OpenTelemetry/Sentry/Langfuse (no accounts at $0). |
| 13 Testing | ✅* | 46 backend pytest tests (auth, isolation, RBAC, ingestion, hybrid retrieval, WO/report, analytics, pagination, LLM fallback mocked), mobile full `tsc --noEmit` + core logic checks. *No Maestro E2E / device test yet. |

## Honest MVP limitations / production path
- **In-memory store** (Postgres substitute at $0): resets on restart/redeploy; demo data reseeds. Attachments are base64 in memory (S3 substitute), ingestion runs synchronously in-process (Celery/Redis substitute) with real states/retry.
- **Local TF-IDF/hash embeddings** (hosted-embedding substitute): lexical, not true semantic. Set `QDRANT_URL` to use the Qdrant adapter; permission filters stay in the API either way.
- **No email provider**: password-reset tokens are returned in-band only when `FIELDIQ_DEMO_MODE=1` (default for this synthetic demo). Set it to `0` and wire a mailer before real users.
- **No App Store/TestFlight**: needs an Apple Developer account ($99/yr) and an EAS/Xcode build. Expo Go preview is free. Privacy policy/App Store metadata not prepared.
- **No Sentry/Langfuse/OpenTelemetry accounts**: structured JSON logs + `/api/v1/metrics` + audit logs substitute; metrics reset on restart.
- **Mobile state**: AsyncStorage instead of Expo SQLite/TanStack Query/Zustand/Expo Router; single-file tab navigation. Document/image pickers load lazily with manual fallbacks.
- Document upload accepts TXT/MD/PDF/DOCX (10 MB, engineer/manager; PDF page numbers preserved, DOCX cites page 1; scanned PDFs need OCR). LLM generation is optional free-tier (below); without keys answers are extractive.
- Password hashing is salted SHA-256 for the demo; production should use Argon2/bcrypt + Postgres row-level security + signed URLs + malware scanning.

## Free-tier LLM setup (Gemini + Groq, $0)
FieldIQ tries providers in order — **Gemini first, Groq fallback, then extractive** — so one free tier rate-limiting doesn't break answers. Response `llm` metadata reports the provider/model actually used, latency, token usage (when returned), attempted providers, and fallback reason.

1. Get a free Gemini key: https://aistudio.google.com/apikey (Google AI Studio).
2. Get a free Groq key: https://console.groq.com/keys (Groq Console).
3. Set them **server-side only** (see `backend/.env.example`):
   ```bash
   export LLM_PROVIDER_ORDER=gemini,groq
   export GEMINI_API_KEY=...        # never commit, never in the mobile app
   export GEMINI_MODEL=gemini-2.5-flash
   export GROQ_API_KEY=...
   export GROQ_MODEL=openai/gpt-oss-120b
   ```
   With Docker Compose, export the same variables in your shell first — they are passed through.
4. Restart the backend. Either key alone works; `LLM_PROVIDER=none` forces extractive answers; `LLM_PROVIDER_ORDER=groq,gemini` reverses priority.

Free tiers have rate limits and terms that can change — check each provider's current limits. Retrieved manual excerpts are sent to the configured provider to generate the answer; don't enable this with confidential manuals until you've reviewed the provider's data terms.

## Deploy backend free on Render
No deploy has been done for you — these steps create it under your own account:
1. Push this repo to GitHub (already the plan), then go to https://render.com and sign up / log in with GitHub (free).
2. **New → Blueprint**, select this repository. Render reads `render.yaml` and creates the `fieldiq-backend` free web service from `backend/Dockerfile`, with `/health` as the health check.
3. When prompted for environment variables, paste your free `GEMINI_API_KEY` and `GROQ_API_KEY` (marked `sync: false`, so they are never stored in the repo). `LLM_PROVIDER_ORDER=gemini,groq` is preset.
4. Deploy, then open `https://<your-service>.onrender.com/health` — expect `{"status":"ok",...}`. API docs at `/docs`.
5. Point the mobile app at it: `EXPO_PUBLIC_API_URL=https://<your-service>.onrender.com npx expo start`.

Free-tier limits to expect: the service **sleeps after inactivity** (first request can take ~30–60s to wake), limited monthly hours/bandwidth, and the in-memory store resets on every restart/redeploy — demo data reseeds, uploaded documents/work orders do not persist. Fine for demos and portfolio; move to Postgres + persistent storage before real use.

## Preview the app on your iPhone (Expo Go, free)
1. Install **Expo Go** from the App Store on your iPhone.
2. On your computer: `git clone https://github.com/saraahmad1114/fieldiq.git && cd fieldiq/apps/mobile`
3. `npm install`
4. `npx expo start` — a QR code appears in the terminal.
5. Open the iPhone Camera, scan the QR code, tap the notification to open FieldIQ in Expo Go. (Phone and computer must be on the same Wi-Fi; if that fails, run `npx expo start --tunnel`.)
6. Sign in with a demo account — tap a role button, or use tech@fieldiq.demo (technician), engineer@fieldiq.demo, manager@fieldiq.demo. Without a backend URL the app runs in clearly-labeled demo/offline mode with seeded synthetic equipment and manuals.
7. Once the backend is hosted (above), restart with it connected:
   `EXPO_PUBLIC_API_URL=https://<your-service>.onrender.com npx expo start`
   Local backend instead: use your computer's LAN IP, e.g. `EXPO_PUBLIC_API_URL=http://192.168.1.10:8000` (not `localhost` — that's the phone itself).
8. Try the core flow: Equipment tab → search "pump" or scan a QR code (camera needs the physical phone) → AI Assistant → ask "What causes pump cavitation?" → check the citation → Work Orders → create one, toggle offline in Profile, and watch it queue and sync.
