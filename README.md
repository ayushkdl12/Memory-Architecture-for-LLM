# Memory Agent — Memory Architecture for LLM Agents

A full working implementation of the architecture proposed in
*"A Memory Architecture for LLM with Temporal Fact Tracking and Selective
Retention"*. It provides:

1. **A database design** — 11-table PostgreSQL schema for structured, versioned
   memory atoms (see [`docs/DATABASE_DESIGN.md`](docs/DATABASE_DESIGN.md)).
2. **A ChatGPT-style agent** — a Next.js chat UI backed by FastAPI, where the
   assistant *remembers facts across sessions*, versioned over time. The LLM
   runs fully **local via Ollama** by default (no API key); Gemini is an
   opt-in provider.
3. **ChatGPT/Claude/Grok-class features** — web search with citations, document
   upload + RAG, custom instructions, memory transparency (chips) + pinning,
   and markdown rendering with code-block artifacts.

```
Next.js UI (chat + memory dashboard)
        │  REST / SSE
   FastAPI backend  ─ services ──  MemoryExtractor · TemporalManager
        │                │        RetentionManager · RetrievalEngine · LLMService
        │                │        WebSearchService · DocumentService
  PostgreSQL (11 tables)  Numpy vector store (embeddings)
```

## Architecture pipeline (one chat turn)
`store message → LLM extraction (JSON atoms, iterative multi-pass) →
temporal versioning → retention check → embed active atoms → semantic
retrieval → active filter → priority ranking → memory context → LLM response
(streamed) → audit logs`

---

## Repository layout

```
backend/            FastAPI service
  app/
    main.py         app + route mounting
    config.py       settings (.env)
    database.py     SQLAlchemy engine
    models.py       ORM models (mirror db/schema.sql)
    provider.py     LLM + vector store singletons
    vectorstore.py  swappable vector store (Numpy / ChromaDB)
  routers/        chat (SSE), sessions, memory (dashboard), documents, settings
  services/       extractor · temporal · retention · retrieval · context · llm
                  websearch · documents
  tests/            pytest (temporal, retention, extraction)
frontend/           Next.js (chat UI + developer dashboard)
db/schema.sql       complete PostgreSQL DDL (the database design deliverable)
docs/               DATABASE_DESIGN.md (ER diagram, table specs, rationale)
```

---

## Prerequisites
- Python 3.12+ & PostgreSQL 17 (returns `brew install postgresql@17`)
- **Ollama** for the default local LLM: `brew install ollama && brew services
  start ollama`
- (Optional, opt-in) A **Gemini API key** from https://aistudio.google.com/apikey

---

## Setup

### 1. Database
```bash
brew install postgresql@17
brew services start postgresql@17

/opt/homebrew/opt/postgresql@17/bin/psql -d postgres <<'SQL'
CREATE ROLE memory WITH LOGIN PASSWORD 'memory_pass';
CREATE DATABASE memory_db OWNER memory;
SQL

# load the schema (11 tables, enums, indexes, triggers, view)
/opt/homebrew/opt/postgresql@17/bin/psql \
  "postgresql://memory:memory_pass@localhost:5432/memory_db" \
  -f db/schema.sql
```
> The backend also auto-creates the schema via `Base.metadata.create_all()`, so
> applying `db/schema.sql` manually is optional.

### 2. Backend
```bash
cd backend
python3 -m venv .venv
./.venv/bin/pip install -r requirements.txt
cp .env.example .env
./.venv/bin/uvicorn app.main:app --reload --port 8001
```
API docs: http://localhost:8001/docs

### 2b. Pull the local models (Ollama, default provider)
```bash
ollama pull llama3.2:3b     # chat model (works well on 8 GB RAM)
ollama pull all-minilm      # embeddings (45 MB)
```

Optional larger local models (pick one via `OLLAMA_CHAT_MODEL` in
`backend/.env` — no code change needed):

```bash
ollama pull deepseek-r1:8b    # ~5.2 GB, reasoning (DeepSeek-R1 distilled, Q4_K_M)
ollama pull deepseek-r1:14b   # ~9.0 GB, stronger reasoning (Q4_K_M)
```

| Model | Size (Q4_K_M) | Fits well on | Notes |
|-------|---------------|--------------|-------|
| `llama3.2:3b` | ~2.0 GB | 8 GB RAM, any GPU | Default; fast, incl. JSON extraction |
| `deepseek-r1:8b` | ~5.2 GB | 8 GB VRAM (100% GPU), 16 GB RAM | Reasoning (`<think>`); good chat, slow extraction |
| `deepseek-r1:14b` | ~9.0 GB | 16 GB RAM + 8 GB VRAM (GPU+CPU offload) | Reasoning; strongest local option here |
| `gemma4:12b` | ~8.0 GB | 16 GB RAM + 8 GB VRAM (mostly GPU) | General chat |
| `qwen3.8:27b` | ~17 GB | 16 GB RAM (heavy CPU offload) | Largest; expect slow tokens/s |

Verified on Windows 11, Intel i5-12400 (6c/12t), 16 GB RAM, NVIDIA RTX 4060
8 GB VRAM: `deepseek-r1:8b` loads 100% on GPU; `deepseek-r1:14b` loads
~62% GPU / 38% CPU (~10 GB resident) and answers via the Ollama API.
> DeepSeek-R1 is a *thinking* model: it spends tokens reasoning before
> answering. That is fine for chat, but for the memory extractor's
> `complete_json` step a non-thinking model (`llama3.2:3b`, `gemma4:12b`)
> is faster and more reliable — see the note under §2c.

### 2c. Choose the LLM provider
`backend/.env` controls the provider via `LLM_PROVIDER`:

| Provider  | `LLM_PROVIDER=` | Requirements                               |
|-----------|-----------------|--------------------------------------------|
| **Ollama** (default) | `ollama` | local, no key; uses `OLLAMA_CHAT_MODEL` + `OLLAMA_EMBED_MODEL` |
| **Gemini** (opt-in)   | `gemini` | `GEMINI_API_KEY` in `backend/.env` |

> On 8 GB RAM use 3–4B models (e.g. `llama3.2:3b`); larger models may swap.
> On 16 GB RAM + 8 GB VRAM, `deepseek-r1:8b` runs fully on GPU and
> `deepseek-r1:14b` runs with CPU offload (see §2b). Note the thinking-model
> caveat: R1 models reason before answering, so memory extraction is slower.
> `GET /api/health` reports the active `llm_provider` and `model`.

### 2d. Web search (optional)
`backend/.env` controls web search via `SEARCH_PROVIDER`:

| Provider       | `SEARCH_PROVIDER=` | Requirements                      |
|----------------|--------------------|-----------------------------------|
| **DuckDuckGo** (default) | `duckduckgo` | none (free HTML endpoint) |
| **Tavily**     | `tavily` | `TAVILY_API_KEY` (free tier) |

The agent searches when the user asks a knowledge/current-events question
(e.g. "what is…", "latest 2026…"), cites numbered sources in the reply, and
logs every search in the `search_logs` table.

### 3. Frontend
```bash
cd frontend
npm install
npm run dev                    # http://localhost:3000
```
Open http://localhost:3000 → chat. Open http://localhost:3000/dashboard to
inspect active atoms, fact-history (temporal versions), retrieval & retention
logs, and run a retention sweep.

---

## Try the memory + versioning
1. In chat: *"My name is XYZ and I prefer Python."*
2. Start a **new chat** and ask *"What language do I prefer?"* → it remembers
   from the stored memory atoms.
3. Say *"Actually, I prefer Go now."*
4. Ask again or open the **Memory → Fact History** tab → you'll see the old
   value closed and the new value made active (temporal versioning with no bad
   old data leaking into answers).

## Read aloud

Use the 🔊 button on an assistant reply to hear it read aloud by your browser.

## Tier-1 features
- **Web search with citations**: click 🔎-capable questions trigger a live
  DuckDuckGo/Tavily search; results are injected as a numbered block the model
  must cite inline (`[1]`, `[2]…`). A "searched the web (n sources)" chip
  appears on the reply, and every search is audited in `search_logs`.
- **Documents**: open Documents from the chat sidebar. Upload a supported PDF or text file, then ask a question, create notes, or generate multiple-choice, true/false, and short-answer quizzes. Responses show source excerpts from the selected file. Passage retrieval uses term overlap for questions and samples across the file for notes and quizzes. Uploaded documents persist in PostgreSQL. Choose **Remember source excerpt** to make a cited passage available in later chats.
- **Custom instructions**: the ⚙️ button opens settings with presets
  (Concise / Friendly / Academic / Tutor / Professional) or a free-text
  instructions box, stored per-user in `user_settings` and injected into every
  system prompt.
- **Memory transparency + pinning**: each reply shows 🧠 chips of which memory
  atoms included in the chat prompt. In the dashboard, the 📌/📍 buttons pin
  or unpin atoms; pinned atoms are never touched by the retention sweep, and a
  **Pinned** tab lists them.
- **Markdown + artifacts**: replies render GitHub-flavored markdown with
  syntax-highlighted code blocks. Each code block has copy and ⧉ Open buttons;
  HTML/SVG blocks open in a sandboxed in-app preview panel (artifacts-lite),
  other languages show a highlighted code panel.

## Tests
```bash
cd backend
./.venv/bin/python -m pytest -q
```

## Notes
- **Local model extraction quality**: small 3–4B models (the default) are
  lossy and pick inconsistent fact keys. The extractor mitigates this with
  (a) up to `MAX_PASSES=3` iterative passes that feed back already-extracted
  atoms, (b) a constrained attribute vocabulary in the prompt, and (c)
  app-side canonicalization of `subject`/`attribute` synonyms. For the best
  extraction quality, switch `LLM_PROVIDER=gemini`.
- **Confidence gating**: atoms are flagged `is_confirmed = FALSE` when the
  extraction confidence is below `CONFIDENCE_AUTO_COMMIT` (default `0.6`);
  they are still stored and retrievable but marked "unconfirmed" in the
  dashboard and as tentative in the prompt. Re-stating the same fact
  (`REINFORCE`) raises its confidence (+0.1, cap 1.0) and confirms it.
- **Retrieval**: candidates below `RETRIEVAL_MIN_SCORE` (cosine, default
  `0.12` for `all-minilm`; the model's scores run low, e.g. the top hit for
  "What is my name?" is ~0.33) are dropped to save context; results are ranked
  by priority, then recency, then similarity. The memory block injected into
  the prompt is date-annotated, budget-limited (`CONTEXT_CHAR_BUDGET`), and
  the response identifies which atoms fit. Active standing rules receive first priority.
- **Seeding a profile via `.docx`**: `backend/scripts/make_profile_docx.py`
  generates `docs/user_profile.docx` (one fact per bullet line, grouped into
  Personal / Work / Technical skills / Preferences / Goals / Projects &
  deadlines / Upcoming events). `backend/scripts/ingest_docx.py` reads it back:
  each line is parsed deterministically (fast and reliable even on small local
  models), with unmatched lines optionally sent to the LLM extractor via
  `--llm-fallback`. Atoms are POSTed to the running backend
  (`POST /api/memory/atoms`), so they get the same temporal versioning,
  confidence gating, and embedding as chat-derived memory. Run it from
  `backend/` with the server up:
  ```
  ./.venv/bin/python scripts/ingest_docx.py        # real run (--dry-run to preview)
  ```
- **Retention**: the numeric retention score is stored on every
  `retention_logs` row and shown in the dashboard, so the sweep threshold can
  be tuned from real data. Session inactivity archives eligible events. Facts, preferences and goals remain available subject to expiry and score-based policy.
- Embeddings use `all-minilm` via Ollama (default) with a local NumPy vector
  store (a dependency-free stand-in for FAISS). Switch to ChromaDB by setting
  `VECTOR_STORE_PROVIDER=chroma` and installing `chromadb`.
- The data model and temporal/retention rules are designed to be decoupled so
  any component (LLM, vector store, RDBMS) can be swapped without touching the
  others, as required by the proposal.

---

## Evaluation & benchmarks

Full protocol and baseline numbers live in [`evaluation/README.md`](evaluation/README.md)
and [`evaluation/REPORT.md`](evaluation/REPORT.md). Summary of the verified
baselines (Ollama `llama3.2:3b` reader/extractor, PostgreSQL-backed arms):

| Suite | Cases | Stateless | Vector | Memory (atoms) | Memory + quotes |
|---|---|---:|---:|---:|---:|
| Synthetic (update/recall/clutter) | 150 | 0 | 136 | 120 → **147** after fixes | **150** |
| Untouched holdout (5 groups) | 30 | 12 | 23 | 19 → **30** after fixes | 20 → **30** |
| LoCoMo-MC10 overall / adversarial | 1986 | — | 40.2% / 15.2% | 44.7% / 54.0% before retention | 42.9% / 55.2% after |
| Local readers (frozen contexts) | 62×3 arms ×4 models | see `evaluation/local_readers/RESULTS.md` | | | |

Offline audits re-verified on this machine (no DB): `evaluation/phase2/audit.py`
reproduces 0/136/120 exactly; `evaluation/phase3b/audit_fourarm_150.py` and
`evaluation/phase4/verify_longmemeval.py` validate the stored rows.

### Newer local models (Xtensap branch `feat/deepseek-r1-ollama-models`)

Models verified installed on this PC (Windows 11, i5-12400, 16 GB RAM,
RTX 4060 8 GB VRAM): `deepseek-r1:8b` (5.2 GB, 100% GPU) and `deepseek-r1:14b`
(9.0 GB, CPU+GPU offload), plus `gemma4:12b`, `qwen3.8:27b`, `all-minilm`
(embeddings). See [`docs/LOCAL_MODELS.md`](docs/LOCAL_MODELS.md).

Code change (this branch): `OllamaLLM.complete_json` disables thinking for
DeepSeek-R1/Qwen3 models during extraction (`think=False`) and falls back to
parsing JSON from the `thinking` field if `content` is empty — with unit tests
in `backend/tests/test_ollama_llm.py`. Without this, R1 extraction returns
empty/invalid JSON because reasoning consumes the output budget.

Same-data benchmarks (identical case files, personas, prompts, scorers):

- **Reader benchmark** (`evaluation/local_readers/run_new_models.py`, frozen
  62 cases × 3 arms) — `deepseek-r1:8b` complete (186 gens): correction
  0/6 · **6/6** · 1/6; LongMemEval F1 0.042 · 0.129 · 0.212 (1/7 exact);
  LoCoMo-MC10 3/49 · 4/49 · 7/49; 181/186 nonempty finals, 5 at token limit;
  median 0.3 s (letter arm) vs seconds-scale free-text. Baseline bests were
  only 4–6/6 correction and 10/49 LoCoMo. Remaining models in progress;
  report via `evaluation/local_readers/report_new_models.py` →
  `RESULTS_NEW_MODELS.md`.
- **Extraction + answer benchmark** (`evaluation/phase3b/run_new_models_extraction.py`,
  production extractor + in-memory temporal semantics, no DB) on synthetic 150
  and holdout 30. Smoke (pilot, R1-8B): cases 0–2 all memory arms correct,
  stored+injected, but extraction on update/clutter turns took 79–126 s/turn
  — R1 is the wrong tool for extraction latency; use it as *reader/chat* and
  a non-thinking model for extraction. Scorer: `score_new_models_extraction.py`.
- **Scale benchmark** (`evaluation/phase3b/scale_benchmark_new_models.py`,
  NumPy + embedding, same seed/protocol as `performance/retrieval.py`):
  median warm query 9.8 ms @100, 12.4 ms @1k, 17.6 ms @5k atoms
  (`evaluation/phase3b/scale_benchmark_new_models.json`); dominated by query
  embedding, near-flat scaling.

Hardware limits (documented, not hidden): PostgreSQL was not running and
`llama3.2:3b` was not pulled on this machine, so DB-backed harnesses could not
be re-run; offline audits + scale benchmark + frozen-context reader runs were
used instead, with deviations stated in each runner's docstring.

## Contributors

| Contributor | Work |
|---|---|
| `ayushkdl12` / Aayush Kandel (prior) | Original architecture, backend, frontend, Phases 1–6 evaluations (commits through `cdbe87e`), DeepSeek-R1 model documentation (`e38f7be`). |
| Xtensap (this branch) | Thinking-model extraction fix + tests; newer-model reader/extraction/scale benchmarks on identical frozen data; reports (`RESULTS_NEW_MODELS.md`); this guide. Tracked in [`docs/COLLABORATION.md`](docs/COLLABORATION.md). |

Next branches should cut from `feat/deepseek-r1-ollama-models` and keep new
artifacts in the existing `evaluation/` composition (`<phase>/runs/` for raw
rows, `RESULTS*.md` for summaries).
