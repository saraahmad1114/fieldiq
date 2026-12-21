# FieldIQ — AI Field Operations Assistant

iOS-first React Native (Expo + TypeScript) app + Python FastAPI backend for industrial equipment maintenance. Built from FieldIQ PRD v1.0 as a $0, demo-ready MVP with synthetic data only.

**Core workflow:** identify equipment (search/QR) → retrieve approved knowledge → cited troubleshooting → document the work (work orders), online or offline.

## Architecture
- `apps/mobile` — Expo app: Home / Equipment / AI Assistant / Work Orders / Profile tabs, QR scan (expo-camera) with manual fallback, offline cache + drafts + sync queue (AsyncStorage), secure session storage, grounded cited answers with insufficient-evidence and safety warnings.
- `backend` — FastAPI modular monolith: auth + roles (technician/engineer/manager), organization isolation, equipment/QR/history, document ingestion + chunking, keyword (BM25-ish) retrieval, extractive cited `/ai/chat`, work orders with idempotency keys, feedback, consistent error envelope + request IDs.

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
- Answers are extractive from retrieved manual chunks with document/page citations; no evidence → explicit insufficient-evidence response. Specs/citations are never invented.
- High-risk topics (lockout/tagout, electrical, pressure, bypassing interlocks, confined space) trigger a warning to follow approved procedures and use qualified personnel. FieldIQ never operates machinery or replaces approved procedures.
- All equipment/manuals are synthetic demo data.

## Honest MVP limitations / production path
- No hosted LLM, Qdrant, Postgres, S3, or Celery yet ($0 constraint): retrieval is keyword/BM25-ish behind a module boundary ready for hybrid vector+keyword; store is in-memory (resets on restart). Provider config for production: server-side env vars (e.g. LLM_API_KEY, DATABASE_URL, QDRANT_URL) — never in the mobile app.
- No App Store/TestFlight build: that needs an Apple Developer account ($99/yr) and EAS/Xcode build. Expo Go preview is free.
- Document upload accepts TXT/MD (and JSON text); PDF/DOCX extraction, embeddings, streaming SSE, attachments/photos, and push are next steps per PRD roadmap.
- Mobile typecheck: core/data strict-tsc verified; full Expo typecheck after `npm install`.
