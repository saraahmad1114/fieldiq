"""FieldIQ RAG retrieval evaluation harness ($0, synthetic data).

Computes Recall@5 and MRR against backend/eval_dataset.json using the
exact production retrieve() pipeline (BM25 + local TF-IDF/hash vector +
rerank, permission filters included).

Usage:  .venv/bin/python eval_retrieval.py [--json]
"""

from __future__ import annotations

import json
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).parent))

import main as fieldiq  # noqa: E402


def run() -> dict:
    dataset = json.loads(
        (pathlib.Path(__file__).parent / "eval_dataset.json").read_text())
    user = fieldiq.store.users_by_email["tech@fieldiq.demo"]
    rows = []
    recall_hits = 0
    reciprocal_ranks = []
    for case in dataset["cases"]:
        retrieved = fieldiq.retrieve(
            user, case["question"], case.get("equipment_id"), limit=5)
        retrieved_ids = [c["id"] for c in retrieved]
        relevant = set(case["relevant_chunk_ids"])
        hit = bool(relevant & set(retrieved_ids[:5]))
        recall_hits += int(hit)
        rr = 0.0
        for rank, cid in enumerate(retrieved_ids, start=1):
            if cid in relevant:
                rr = 1.0 / rank
                break
        reciprocal_ranks.append(rr)
        rows.append({
            "id": case["id"], "question": case["question"],
            "relevant": sorted(relevant), "retrieved_top5": retrieved_ids,
            "hit_at_5": hit, "reciprocal_rank": round(rr, 4),
        })
    total = len(dataset["cases"]) or 1
    return {
        "cases": total,
        "recall_at_5": round(recall_hits / total, 4),
        "mrr": round(sum(reciprocal_ranks) / total, 4),
        "retrieval_index": fieldiq.vector_index().name,
        "rows": rows,
    }


if __name__ == "__main__":
    result = run()
    if "--json" in sys.argv:
        print(json.dumps(result, indent=2))
    else:
        print(f"Cases: {result['cases']}")
        print(f"Recall@5: {result['recall_at_5']:.3f}")
        print(f"MRR: {result['mrr']:.3f}")
        print(f"Index: {result['retrieval_index']}")
        for row in result["rows"]:
            mark = "HIT " if row["hit_at_5"] else "MISS"
            print(f"[{mark}] {row['id']} rr={row['reciprocal_rank']} "
                  f"top={row['retrieved_top5'][:3]}")
