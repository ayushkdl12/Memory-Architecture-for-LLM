"""Phase 3B.5: Scale benchmark at 500, 2,000, and 5,000 active atoms.

Documents warmup, repetitions, query mix, backend, index construction,
cold vs. warm retrieval latencies, and separate extraction latencies
(median and p95 in ms).
"""
from __future__ import annotations

import argparse
import json
import os
import platform
import sys
import tempfile
import time
from pathlib import Path
from uuid import uuid4

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_OUT = ROOT / "evaluation" / "phase3b" / "runs" / "scale_benchmark.json"

QUERIES = [
    "What is the deadline?",
    "Who is my manager?",
    "What is my project?",
    "Where do I work?",
    "Which editor do I prefer?",
]

EXTRACTION_SAMPLES = [
    "My employer is Cedar 417.",
    "I prefer Neovim for coding and I also have a meeting next Tuesday.",
    "Actually, my project is now called Quartz 812 instead of Pine 909.",
    "Thanks, see you tomorrow!",
    "My colleague's hometown is Bergen.",
]


def _require_isolated_db() -> str:
    db_url = os.getenv("DATABASE_URL", "")
    db_name = db_url.split("/")[-1]
    if not db_name.startswith("memory_phase3b_"):
        raise SystemExit(
            f"Refusing to run on non-isolated database '{db_name}'. "
            "Set DATABASE_URL to a dedicated memory_phase3b_* database."
        )
    return db_name


def run_benchmark(sizes: tuple[int, ...] = (500, 2000, 5000), warmup: int = 5, reps: int = 20) -> dict:
    sys.path.insert(0, str(ROOT / "backend"))
    from sqlalchemy import insert, select, text
    from app.database import SessionLocal
    from app.demo import get_or_create_demo_user
    from app.models import MemoryAtom
    from app.provider import get_llm
    from app.services.context import assemble_memory_context
    from app.services.extractor import MemoryExtractor
    from app.services.retrieval import RetrievalEngine
    from app.vectorstore import NumpyVectorStore

    llm = get_llm()
    rng = np.random.default_rng(827)
    qvectors = np.asarray(llm.embed(QUERIES), dtype=np.float32)

    # 1. Separate extraction benchmark (warmed up, 3 reps over 5-message mix)
    extractor = MemoryExtractor(llm)
    _ = extractor.extract(EXTRACTION_SAMPLES[0], "")  # warmup
    ext_samples_ms: list[float] = []
    for _ in range(3):
        for msg in EXTRACTION_SAMPLES:
            t0 = time.perf_counter()
            extractor.extract(msg, "")
            ext_samples_ms.append((time.perf_counter() - t0) * 1000.0)

    # 2. Retrieval scale benchmark at 500, 2,000, 5,000 active atoms
    scale_results = []
    with SessionLocal() as db, tempfile.TemporaryDirectory() as directory:
        user = get_or_create_demo_user(db)
        if db.scalar(select(MemoryAtom).limit(1)):
            raise RuntimeError("Use an empty isolated database")

        vs = NumpyVectorStore(directory, llm)
        current_count = 0
        for n in sizes:
            new_rows = []
            for i in range(current_count, n):
                uid = uuid4()
                content = f"Synthetic profile record number {i}"
                new_rows.append({
                    "memory_id": uid,
                    "user_id": user.user_id,
                    "memory_type": "FACT",
                    "category": "scale",
                    "subject": "user",
                    "attribute": f"attr_{i}",
                    "value": str(i),
                    "content": content,
                    "priority": "MEDIUM",
                })
                vec = qvectors[i % len(QUERIES)] + rng.normal(0, 0.012, qvectors.shape[1])
                vs.records.append({"memory_id": str(uid), "content": content, "metadata": {}, "vector": vec.tolist()})

            db.execute(insert(MemoryAtom), new_rows)
            db.flush()
            current_count = n

            idx_t0 = time.perf_counter()
            vs._rebuild_matrix()
            index_build_ms = (time.perf_counter() - idx_t0) * 1000.0

            engine = RetrievalEngine(db, vs, llm)

            # Cold first query
            cold_t0 = time.perf_counter()
            cold_atoms = engine.retrieve(user.user_id, QUERIES[0])
            assemble_memory_context(cold_atoms)
            cold_ms = (time.perf_counter() - cold_t0) * 1000.0

            # Warmup + measured warm queries
            warm_ms: list[float] = []
            for i in range(warmup + reps):
                t0 = time.perf_counter()
                atoms = engine.retrieve(user.user_id, QUERIES[i % len(QUERIES)])
                assemble_memory_context(atoms)
                elapsed_ms = (time.perf_counter() - t0) * 1000.0
                if i >= warmup:
                    warm_ms.append(elapsed_ms)

            sql_bytes = db.scalar(text("SELECT pg_total_relation_size('memory_atoms')"))
            np_bytes = sum(p.stat().st_size for p in Path(directory).iterdir())
            scale_results.append({
                "active_atoms": n,
                "index_build_ms": round(index_build_ms, 2),
                "cold_query_ms": round(cold_ms, 2),
                "warm_median_ms": round(float(np.median(warm_ms)), 2),
                "warm_p95_ms": round(float(np.percentile(warm_ms, 95)), 2),
                "postgres_bytes": sql_bytes,
                "numpy_bytes": np_bytes,
            })

    return {
        "hardware": platform.machine(),
        "os": platform.platform(),
        "backend": "postgresql+numpy",
        "chat_model": llm.chat_model,
        "embed_model": llm.embed_model,
        "protocol": {
            "warmup_queries": warmup,
            "measured_queries": reps,
            "query_mix": QUERIES,
            "extraction_mix_size": len(EXTRACTION_SAMPLES),
        },
        "extraction_latency_ms": {
            "median_ms": round(float(np.median(ext_samples_ms)), 2),
            "p95_ms": round(float(np.percentile(ext_samples_ms, 95)), 2),
            "n_samples": len(ext_samples_ms),
        },
        "retrieval_scale": scale_results,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Run Phase 3B.5 scale benchmark.")
    parser.add_argument("--output", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args()
    _require_isolated_db()
    report = run_benchmark()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
