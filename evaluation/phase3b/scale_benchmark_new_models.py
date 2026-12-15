"""Warm retrieval scale benchmark (NumPy half of performance/retrieval.py).

The committed performance/retrieval.py needs PostgreSQL for SQL hydration
sizes; this offline variant measures the identical query path that does
not need a database: all-minilm query embedding + NumPy cosine search over
synthetic atoms clustered around the real query embeddings, at
100 / 1,000 / 5,000 atoms (same sizes, seeds and warm-up protocol as the
stored performance/results.json), and reports the size of the on-disk
.npy index. Run from the repo root; writes scale_benchmark_new_models.json
next to this file.
"""
from __future__ import annotations

import json
import platform
import sys
import tempfile
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
from app.services.ollama import OllamaLLM  # noqa: E402
from app.vectorstore import NumpyVectorStore  # noqa: E402


def main() -> None:
    llm = OllamaLLM(chat_model="deepseek-r1:8b")  # embed model is what matters
    rng = np.random.default_rng(827)  # same seed as performance/retrieval.py
    queries = ["What is the deadline?", "Who is my manager?",
               "What is my project?", "Where do I work?",
               "Which editor do I prefer?"]
    qvectors = np.asarray(llm.embed(queries), dtype=np.float32)
    results = []
    with tempfile.TemporaryDirectory() as directory:
        vs = NumpyVectorStore(directory, llm)
        rows = 0
        for n in (100, 1000, 5000):
            for i in range(rows, n):
                uid = f"00000000-0000-0000-0000-{i:012d}"
                content = f"Synthetic profile record number {i}"
                vector = qvectors[i % len(queries)] + rng.normal(
                    0, 0.012, qvectors.shape[1])
                vs.records.append(dict(memory_id=uid, content=content,
                                       metadata={}, vector=vector.tolist()))
            rows = n
            vs._rebuild_matrix()
            samples = []
            for i in range(25):  # 5 warm-up + 20 timed, as in the stored run
                t0 = time.perf_counter()
                hits = vs.query(llm.embed([queries[i % len(queries)]])[0], top_k=8)
                elapsed = (time.perf_counter() - t0) * 1000
                assert len(hits) == 8, len(hits)
                if i >= 5:
                    samples.append(round(elapsed, 2))
            results.append(dict(
                size=n,
                median_ms=float(np.median(samples)),
                p95_ms=float(np.percentile(samples, 95)),
                samples_ms=samples,
                numpy_files_bytes=sum(p.stat().st_size
                                       for p in Path(directory).iterdir()),
            ))
            print(f"n={n} median={np.median(samples):.1f}ms "
                  f"p95={np.percentile(samples, 95):.1f}ms", flush=True)
    out = dict(hardware=platform.machine(), os=platform.platform(),
               embedding_model=llm.embed_model, results=results,
               note=("NumPy search + query embedding only; SQL hydration "
                     "sizes require PostgreSQL (see performance/results.json)."))
    dest = Path(__file__).with_name("scale_benchmark_new_models.json")
    dest.write_text(json.dumps(out, indent=2) + "\n", encoding="utf-8")
    print("wrote", dest)


if __name__ == "__main__":
    main()
