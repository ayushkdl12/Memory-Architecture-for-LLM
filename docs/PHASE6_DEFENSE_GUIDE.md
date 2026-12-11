# Phase 6 — Defense Presentation & Live Demo Guide

## 1. Recommended Slide Structure (10–12 Minutes)
1. **Problem Statement:** Why stateless LLMs and raw vector RAG fail on changing user facts, multi-person attribution, and withdrawals.
2. **System Architecture:** 11-table PostgreSQL schema (`memory_atoms`, `fact_versions`, `retrieval_logs`, `retention_logs`) + hybrid deterministic/LLM extraction + NumPy/Chroma vector index + Next.js Memory Inspector.
3. **Temporal Versioning & Selective Retention:** How `TemporalManager` closes superseded `(subject, attribute)` atoms without losing history, and how `RetentionManager` archives stale events and idle sessions.
4. **Controlled Evaluation (Phase 3A/3B):**
   - 150-case four-arm replay (`0/150` stateless → `136/150` vector → `147/150` structured → `150/150` structured+quotes; `p = 0.0074` / `0.0001`).
   - Clearly state this is a **development** benchmark and show the frozen Phase 3B protocol for the independent 30-conversation study.
5. **External Benchmarks (Phase 4):**
   - LoCoMo-MC10 (`1,986` questions): `397` → `798` → `887` (`before`) / `852` (`after`), plus macro Recall@8 (`0.4065` → `0.5111`/`0.5268`). Explicitly note supplied-observation ingestion.
   - LongMemEval 7-case oracle pilot & 744-generation local reader comparison.
6. **Ablations & Scale:** Active-version filter (`3/50` → `27/50`), warm retrieval under `40 ms` up to `5,000` active atoms.
7. **Human Evaluation & Inspector Pilot Design (Phase 5):** Blinded 72-reply + 120-reply protocols and 5-incident developer diagnosis study (pending participant collection).
8. **Live Demo / Fallback Video & Q&A.**

---

## 2. Live Demo Rehearsal Script (1 Success + 1 Traced Failure)

### A. Successful Temporal Update (Live Chat + Dashboard)
1. Start backend (`uvicorn app.main:app --port 8001`) and frontend (`npm run dev`).
2. In chat: *"My employer is Fern 521."* → Start a **new chat** and ask *"Who is my employer?"* → Assistant answers `Fern 521`.
3. In chat: *"That has changed. My employer is Dune 590."* → Ask *"Who is my employer?"* → Assistant answers `Dune 590`.
4. Open `/dashboard` → **Fact History** tab: show `Fern 521` closed (`is_active = false`, `valid_until` set) and `Dune 590` active, linked via `fact_versions`.

### B. Traced Failure Walkthrough (Evaluation Dashboard / Audit)
1. Open `evaluation/phase3b/runs/fourarm_150_audit.json` (or `/evaluation` LoCoMo trace inspector).
2. Show **Case 147** (`memory` arm):
   - **Extraction & Storage:** `Pine 697` extracted and stored as the sole active atom (`stored: true`).
   - **Retrieval & Packing:** `Pine 697` ranked and injected into `<memory context>` (`injected: true`).
   - **Generation Failure:** `llama3.2:3b` returned `"Unknown"` in `memory` (fixed to `"Pine 697"` when `source_quote` was attached in `memory_quotes`).
   - **Takeaway:** Separating storage/retrieval from reader generation pinpoints *where* failures occur.

### C. Fallback Recording Checklist
- Record a 2-minute 1080p screen capture of Steps A and B with Ollama running locally before the defense in case of live-demo latency spikes.
