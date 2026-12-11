# Phase 3B Protocol — Independent Evaluation and Architecture Experiments

**Date Frozen:** 2026-12-11  
**Baseline Git Revision:** `1de0209a1f9ea7ce32380608b500d0190ea121fa`  
**Owner Go/No-Go Thresholds:** Undecided (report accuracy and latency deltas; leave go/no-go decision open until owner specifies acceptable maximum accuracy loss and latency increase).

---

## 1. Production vs. Evaluation Path Differences

Inspection of `backend/app/routers/chat.py`, `backend/app/services/{extractor,temporal,retrieval,context,retention}.py`, `evaluation/synthetic/experiment.py`, `evaluation/phase3/untouched_study.py`, `evaluation/synthetic/version_ablation.py`, and `evaluation/performance/retrieval.py` establishes the following structural differences:

| Aspect | Production (`chat.py`) | Synthetic Harness (`experiment.py` / `untouched_study.py`) |
|---|---|---|
| **Session boundaries & withdrawal** | Resolves `previous_id` strictly within the same `session_id` (`Message.session_id == session.session_id`). | Creates a new `ChatSession` per turn and passes `previous_id` across synthetic session boundaries. |
| **Retention pass** | Runs `reactivate_session_atoms`, `expire_due_atoms`, `auto_archive`, and `archive_idle_sessions` at the start of every turn. | Does not run retention during turn ingestion. |
| **Extraction context** | Passes `body.history[-6:]` (`role: content`) as `turn_context`. | Passes `""` (empty string) as `turn_context`. |
| **Vector store** | Incremental `upsert` / `delete` on persistent `NumpyVectorStore` / ChromaDB. | Embeds all turns and atoms once after ingestion into in-memory `IndexedVectors`. |
| **Reader prompt & decoding** | `SYSTEM_PROMPT` + custom instructions + chat history + streamed completion. | Fixed single-turn prompt (`"Answer the question briefly using only the supplied context. If the answer is absent, reply Unknown."`), `llama3.2:3b`, `temperature=0`, `seed=42`, `num_predict=30`. |
| **Quoted arm formatting** | Not used in production (`assemble_memory_context` only). | `experiment.py` formats `memory_quotes` as `f"{atom.content} [source: {quote}]"` without `direct_lookup` or metadata prefix, whereas `memory` uses `assemble_memory_context` (`[Type|Priority] (since Mon YYYY): ...` or `User's current <attr>: <val>`). |

**Phase 3B Primary Study Rule:** Preserve real session boundaries in the primary four-condition study (implicit withdrawal only within the same `session_id`). Report explicitly linked cross-session replays as a separate condition if run.

### Deterministic vs. Model Extraction Routing (`extractor.py`)
`MemoryExtractor.extract()` bypasses the LLM (`passes = 0`) when:
1. `is_withdrawal(message)` or `_SOCIAL_TURN.fullmatch(message.strip())` matches (returns `[]`).
2. All sentence clauses are questions (`is_question`) or nondisclosures (`_NONDISCLOSURE`) (returns `[]`).
3. Every remaining declaration part matches `_explicit_slot(c)` (explicit `"My <attr> is <CapValue>"`, `"I prefer <Val>"`, or `"My <owner>'s <attr> is <CapValue>"`).
Otherwise, `MemoryExtractor` runs up to `MAX_PASSES = 3` passes of `self.llm.complete_json(...)`, validating each proposal's `source_quote` against the current message declarations.

---

## 2. Primary Comparison & Four-Arm Design

All four arms receive identical input histories, timestamps, user identity, session order, questions, reader instructions, and decoding (`llama3.2:3b`, `temperature=0`, `num_predict=30`, prespecified seeds `42` and `20261211`). Each question is asked independently without ingesting the evaluation question or future turns.

| Arm | Evidence Supplied to Reader |
|---|---|
| **A (`stateless`)** | Empty memory context (`""`) and no conversation history. |
| **B (`vector`)** | Top-8 cosine-ranked original turns with speaker and timestamp preserved. |
| **C (`memory`)** | Ranked active structured atoms using the production retrieval & base serialization path. |
| **D (`memory_quotes`)** | Exact same ranked active atoms as Arm C, with each atom's own `source_quote` joined by `memory_id` and `source_message_id` (absent quotes logged; never filled by a separate retrieval). |

- **Shared Snapshot & Ranking:** Structured ingestion runs once per conversation; its active snapshot and candidate ranking are frozen before Arms C and D run so access counts do not drift between arms.
- **Context Budget:** Strict `768` UTF-8 byte ceiling for the memory block (including `<memory context>` / `</memory context>` delimiters). Complete evidence units are added in rank order; omitted units are logged.
- **Matched-Item Sensitivity Check:** When attaching quotes in Arm D displaces lower-ranked atoms compared to Arm C within the 768-byte ceiling, log the displaced atoms and optionally evaluate Arm C restricted to the Arm D included atom IDs.
- **Arm Ordering:** Arm evaluation order is shuffled reproducibly per conversation (`seed=42`).

---

## 3. Metrics, Denominators, and Statistical Plan

| Metric | Definition & Denominator |
|---|---|
| **Current-value accuracy** | Fraction of answerable questions where the normalized reference value is present and any supplied stale/wrong-person value is absent. |
| **Stale answer rate** | Fraction of questions with a superseded/withdrawn stale value (`stale` opportunity) where the response asserts the stale value as current (correct historical references excluded in human review). |
| **Wrong-person attribution rate** | Fraction of `two_people` / multi-entity attribution opportunities where the response attributes another person's value to the queried target. |
| **Unsupported assertion rate** | Fraction of responses asserting a specific value not supported by the supplied context (on missing/negation cases or fabricated values). |
| **Correct abstention rate** | Fraction of unanswerable (`negation`, `missing`) questions where the response abstains (e.g., `"Unknown"` / explicit non-knowledge). |
| **False abstention rate** | Fraction of answerable questions where the response abstains. |
| **Latency & resource metrics** | Ingestion time (ms), retrieval time (ms), generation time (ms), first-token latency (ms when streaming/available), actual UTF-8 bytes, prompt/output tokens, evidence coverage, missing-measurement count. |

- **Expected Direction:** Structured memory (C, D) reduces stale and wrong-person errors compared to raw vector retrieval (B) and outperforms no-memory (A) on answerable questions; Arm D may reduce wrong-person/stale errors further at higher byte/token cost.
- **Failure Handling & Tie Rules:** Provider/API failures are recorded separately from incorrect answers and never scored as model errors. Ties are counted explicitly in paired wins/ties/losses.
- **Confidence Intervals & Tests:** 95% bootstrap confidence intervals (10,000 resamples) over conversations, averaging repeat seeds within a conversation before resampling. Exact two-sided McNemar's test for single paired binary comparisons. Subgroup counts (n=6 per category) are treated as descriptive only.
- **Exclusions:** None prespecified; any incomplete/provider-failed case is reported with its exact failure reason and excluded only from paired complete-case counts with explicit denominator reporting.
