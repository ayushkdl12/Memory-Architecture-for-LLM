# Phase 6 — Consolidated Research Report & Reproducibility Ledger

**Repository:** `memory-agent`  
**Baseline Git Revision:** `1de0209a1f9ea7ce32380608b500d0190ea121fa`  
**Status:** Technical implementation, offline reconciliations, development evaluations, ablations, and scale benchmarks verified. Independent 30-conversation inference, human reply ratings, and developer inspector pilot remain **pending external/human participation**.

---

## 1. Verified Architecture & Configuration

- **Relational Schema:** 11-table PostgreSQL schema (`db/schema.sql`, documented in [DATABASE_DESIGN.md](DATABASE_DESIGN.md)), centered on `memory_atoms` (`FACT`, `PREFERENCE`, `GOAL`, `RULE`, `EVENT`), `fact_versions`, `retrieval_logs`, and `retention_logs`.
- **Temporal Policy:** `TemporalManager` (`backend/app/services/temporal.py`) enforces at most one active version per `(user_id, subject, attribute)` across `FACT`, `PREFERENCE`, `GOAL`, `RULE`; new values close prior active rows (`is_active = FALSE`, `valid_until = now`) and record `fact_versions`. `EVENT` atoms accumulate.
- **Extraction Routing:** `MemoryExtractor` (`backend/app/services/extractor.py`) uses deterministic `_explicit_slot` parsing (`passes = 0`) for unambiguous single-slot declarations, filters withdrawals and nondisclosures, and invokes `MAX_PASSES = 3` iterative JSON extraction otherwise.
- **Retrieval & Context Packing:** `RetrievalEngine` (`backend/app/services/retrieval.py`) applies semantic pre-retrieval (`all-minilm:latest`, `top_k = 8`, `RETRIEVAL_MIN_SCORE = 0.12`), active-status filtering (`is_active AND valid_until IS NULL`), type-relevance filtering (`RULE` always, `GOAL` on task queries), and priority/recency/similarity ranking. Controlled evaluations cap the serialized `<memory context>` block at **768 UTF-8 bytes**.
- **Local Models Verified:** `llama3.2:3b` (`a80c4f17acd5`), `all-minilm:latest` (`1b226e2802db`).

---

## 2. Reconciled Experimental Results & Evidence Links

> [!IMPORTANT]
> Development evaluations (Phase 3A `30` cases, Phase 3B `150` templated cases) measure system behavior on inspected templates and **do not** establish independent generalization. LoCoMo structured replays ingested supplied gold observations and event summaries rather than live dialogue extraction.

| Study / Benchmark | Scope & Condition | Observed Result | Input / Command / Output Evidence |
|---|---|---|---|
| **Phase 3A Development Replay** | 30 cases (5 categories × 6), `llama3.2:3b` | No memory `12/30`, Vector `23/30`, Structured `30/30`, Quoted `30/30` | `evaluation/phase3/RESULTS.md` · `evaluation/phase3/final_results.jsonl` |
| **Phase 3B 150-Case Four-Arm Replay** *(dev)* | 150 templated cases (50 update/recall/clutter), `llama3.2:3b` | `stateless` `0/150`, `vector` `136/150`, `memory` `147/150`, `memory_quotes` `150/150` | `evaluation/synthetic/test_cases.json` · `python3 evaluation/phase3b/audit_fourarm_150.py` · `evaluation/phase3b/runs/fourarm_150_audit.json` |
| **150-Case Paired Stats** *(dev)* | `memory` vs `vector` / `memory_quotes` vs `vector` | `memory` vs `vector`: `13` wins, `2` losses (`p = 0.007385`); `memory_quotes` vs `vector`: `14` wins, `0` losses (`p = 0.000122`) | `evaluation/phase3b/runs/fourarm_150_audit.json` |
| **Phase 3B.5 Active-Version Ablation** | 50 update cases (unfiltered vs active) | `3/50` unfiltered vs `27/50` active (`36` changed prompts) | `evaluation/synthetic/ablation_results.jsonl` |
| **Phase 3B.5 Ordering & Retention Ablations** | 30 holdout cases (`untouched_holdout.json`), 768-byte cap | Priority vs shuffled: `30/30` vs `30/30` (`0` changed); Retention off vs on (+45d): `30/30` vs `30/30` | `backend/.venv/bin/python evaluation/phase3b/run_ablations.py` · `evaluation/phase3b/runs/ablations.json` |
| **Phase 3B.5 Scale Benchmark** | 500 / 2,000 / 5,000 active atoms (`postgresql+numpy`) | Warm retrieval median/p95: `39.74/50.69 ms` (500), `34.13/36.08 ms` (2k), `33.81/40.72 ms` (5k); Extraction (`n=15`): `10.89 s` med / `21.27 s` p95 | `backend/.venv/bin/python evaluation/phase3b/benchmark_scale.py` · `evaluation/phase3b/runs/scale_benchmark.json` |
| **Phase 4 LoCoMo-MC10 Reconciliation** | 1,986 questions across 10 conversations (supplied observations) | `closed_book` `397/1986` (`20.0%`), `raw_turns` `798/1986` (`40.2%`), `before` `887/1986` (`44.7%`), `after` `852/1986` (`42.9%`) | `python3 evaluation/phase4/reconcile_locomo.py` · `evaluation/phase4/locomo_reconciliation.json` |
| **Phase 4 LoCoMo Retrieval@8** | 1,982 resolvable gold sets (`4` missing) | `raw_turns` R@8 `0.4065` / Hit `0.4591` / MRR `0.2585`; `before` R@8 `0.5111` / Hit `0.5737` / MRR `0.2350`; `after` R@8 `0.5268` / Hit `0.5878` / MRR `0.2073` | `evaluation/phase4/locomo_reconciliation.json` |
| **Phase 4 LongMemEval Oracle Pilot** | 7 oracle cases (1 per category) | `none` `0.0399` F1 (`0/7` exact), `vector` `0.1058` F1 (`0/7` exact), `architecture` `0.2029` F1 (`1/7` exact), session R@8 `1.0` | `python3 evaluation/phase4/verify_longmemeval.py` · `evaluation/phase4/longmemeval_verification.json` |
| **Phase 4 Local Reader Comparison** | 744 generations across 4 local models | Verified `744` rows; `qwen3:4b` exhausted 96-token budget on reasoning (`0/39` non-empty free-response finals) | `evaluation/local_readers/RESULTS.md` · `frontend/public/local-reader-results.json` |

---

## 3. Related Work Positioning

- **Raw Vector / RAG Memory:** Embeds raw dialogue turns and retrieves top-k by cosine similarity. Fails on temporal updates and withdrawals because superseded turns remain semantically similar to the query (e.g., `136/150` vs. `147/150` and `150/150` on the 150-case set; `39/50` vs. `48/50` and `50/50` on updates).
- **Mem0:** Extracts and updates memory facts via LLM-driven CRUD operations (`ADD`/`UPDATE`/`DELETE`) over vector-indexed memories. Our architecture enforces deterministic relational versioning (`fact_versions`) in PostgreSQL with explicit `is_active` / `valid_until` invariants and a transparent retention score (`retention_logs`).
- **Zep / Graphiti:** Uses a temporally-aware knowledge graph with bi-temporal edge validity (`t_valid`, `t_invalid`, `t_created`, `t_expired`) for dynamic entity relationships. Our system targets lightweight single-user / small-team deployment using an 11-table relational + vector hybrid (`memory_atoms` + `NumpyVectorStore` / Chroma) with explicit priority ranking, confidence gating, and a developer-facing lifecycle inspector.

---

## 4. Threats to Validity & Pending Work

1. **Template Repetition (150-Case Set):** Built from 5 fixed sentence templates and 3 group structures; independent generalization requires running `evaluation/phase3b/four_arm_runner.py` on the unseen 30-conversation dataset once supplied by the independent author.
2. **LoCoMo Ingestion Path:** Structured LoCoMo scores (`887/1986` before, `852/1986` after) reflect supplied gold observations/events, not live LLM extraction from raw dialogues.
3. **Human Studies Pending:** Both the 72-reply blinded review (`evaluation/controlled/`) and the 120-reply Phase 3B blinded review (`evaluation/phase5/prepare_phase3b_review.py`), as well as the 3–5 developer inspector pilot (`evaluation/phase5/STUDY_PROTOCOL.md`), are **materials ready, human study pending**.
