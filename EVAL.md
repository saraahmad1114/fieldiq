# FieldIQ RAG Evaluation — Baseline

Run: `cd backend && .venv/bin/python eval_retrieval.py`
Dataset: `backend/eval_dataset.json` — 10 labeled synthetic cases against the
seed manuals (pump, compressor, safety), each with expected relevant chunk IDs.
Pipeline under test: the exact production `retrieve()` — BM25 keyword +
local TF-IDF/hash-vector cosine (256-dim, no paid API) fused and reranked,
with org/equipment/access/status permission filters. Qdrant is used instead
of the local index only when `QDRANT_URL` is set.

## Baseline results (2026-12-21, local index)

| Metric | Result | PRD target |
|---|---|---|
| Recall@5 | **1.000** (10/10) | ≥ 0.85 |
| MRR | **1.000** | — (track) |

All 10 cases ranked the labeled chunk first.

## Honest caveats

- This is a **tiny synthetic seed set** (6 chunks in org-1). Perfect scores
  here prove the harness and pipeline wiring, **not** real-world retrieval
  quality. Do not quote 1.000 as production performance.
- Before any real deployment: grow the set to 100+ labeled questions from
  real (licensed) manuals, add hard negatives and paraphrases, and measure
  faithfulness + citation accuracy, not just retrieval.
- Local TF-IDF/hash embeddings capture lexical overlap, not true semantic
  similarity. Hosted embeddings + Qdrant are the production upgrade behind
  the same `vector_index()` interface.
