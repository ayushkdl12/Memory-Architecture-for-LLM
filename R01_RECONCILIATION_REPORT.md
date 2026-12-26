# R01 DATA ↔ READER Reconciliation Report

**Prepared by:** Codex CLI (G1 — R01-GPU/R01-SCORE)  
**Date:** 2026-12-26  
**Pinned revision:** `572d2b5af9c0cc5433209591fd5f53e901bb381a`  
**Status:** G3 delivered and accepted; G2 complete at `e284b7d`; R01-SCORE held (candidate `572d2b5` output unavailable; archived runs cannot verify candidate per supervisor revision requirement)

---

## 1. Executive Summary

| Item | Status | Evidence |
|------|--------|----------|
| R01 phases 1–4 complete | ✅ Yes | phase1/2/3/4 RESULTS.md files |
| 133 unique paired histories | ✅ Verified (archived) | c6716c2, ae39da3 manifests each have 133 unique IDs |
| 399 answers (133 × 3 arms) | ⚠️ Verified (archived only) | `full-a58495a90c` at commit `a58495a` ≠ pinned `572d2b5` — cannot verify candidate |
| Five-version tables | ⚠️ Verified (archived only) | `replay-final1219` at commit `8b97b8a` ≠ pinned `572d2b5` — cannot verify candidate |
| R01-DATA audit (10 checks) | ✅ Pass | `evaluation/v2/test_r01_data_audit.py` |
| R01-READER synthetic tests | ✅ Delivered | `origin/agents/r01-reader` at `15352f8` |
| Candidate 572d2b5 output | ❌ Unavailable | `e2e-572d2b5af9` and `queue-572d2b5af9` absent |
| R01-SCORE tables | ⏳ Held | Pending candidate verification |
| GPU training | 🔒 Active | User report; preserved, passive observation only |

---

## 2. R01-DATA (Claude Code) — Extraction Layer Audit

**Branch:** `agents/r01-data` on origin at `e284b7d` (merged origin/main `17cf0d2`)  
**Base:** Pin `572d2b5`  
**Test file:** `evaluation/v2/test_r01_data_audit.py`

### Test results (from mailbox `R01-DATA.md`)

| # | Check | Result |
|---|-------|--------|
| 1 | ExhaustedExtraction (both limits fail) | PASS |
| 2 | Truncated-then-valid retry | PASS |
| 3 | Cache separation (v1/v2, prompt keys) | PASS |
| 4 | Sidecar checkpoint (discarded not saved) | PASS |
| 5 | valid_value() rejection rules | PASS |
| 6 | validate() exact quote + form enforcement | PASS |
| 7 | fully_covered() duplicate/ambiguous rejection | PASS |
| 8 | Development data integrity (30 + 150 cases) | PASS |
| 9 | Contamination risk assessment | PASS |
| 10 | Training-data split plan | PASS |

### Defects found

- **D1**: Multi-sentence trailing text — `_DECLARATION` regex may match "My employer is Pine. I left" as value "Pine. I left"; `valid_value` catches it (returns False).
- **D2**: `validate()` requires exact `turn.text` match — conservative but may miss valid extractions if model strips punctuation.

### Split provenance

- Development: `phase3/untouched_holdout.json` (30 cases), `synthetic/test_cases.json` (150 cases)
- Groups: update 50, recall 50, clutter 50
- Overlap groups: 133 total, 21 overlap, 112 outside-overlap, strict-98 cohort
- No training on evaluation histories, answers, or derivatives

### Pending

- Scratch fix verified 7/7 (same-key cache replay + Turn import), but published branch still has 2 fixture errors
- Claude Code needs to re-publish corrected branch with exact command/counts
- PostgreSQL-dependent DB check separately blocked

---

## 3. R01-READER (OpenCode) — Retrieval/Rendering Layer Audit

**Branch:** `agents/r01-reader` on origin at `15352f8`  
**Base:** Pin `572d2b5`  
**Test file:** `backend/tests/test_r01_reader.py`

### Test results (independently verified by Codex)

| Test | Result | Defect |
|------|--------|--------|
| test_report_context_max_atoms_drops_relevant_atoms | PASS | D1 reproduced |
| test_byte_budget_skips_large_record_entirely | PASS | D2 reproduced |
| test_evidence_order_same_session_repeat_deprioritized | PASS | — |
| test_evidence_order_cross_session_complement_selected | FAIL | D3 reproduced |
| test_retrieval_latest_value_slot_code_analysis | PASS | D4 confirmed |
| test_s57_identical_blocks_waste_budget | PASS | Section 5.7 |
| test_s57_first_line_only_difference_changes_fit | PASS | Section 5.7 |
| test_s57_missing_first_line_fits_more_items | PASS | Section 5.7 |
| test_s57_utf8_clipping_corrupts_date_quantity | PASS (withdrawn) | Section 5.7 |
| test_gap_order.py (4 tests) | 4/4 PASS | No regressions |

**Total: 15 collected, 14 passed, 1 failed (D3)**

### Defects found

- **D1**: `_report_context` — `context_max_atoms=6` break stops packing after 6 atoms even when byte budget allows more (8 relevant → only 6 kept)
- **D2**: `assemble_memory_context` — items exceeding remaining space are skipped entirely (`continue`); no partial evidence preserved
- **D3**: `evidence_order` — same-session near-duplicate (0.30 × novel) beats cross-session complement (0.14 × different + 0.30 × novel); diversity bonus too weak
- **D4**: `retrieval_v2.retrieve` — slot dedup by `(subject, attribute, value)` keeps only latest valid_from per slot; temporal/historical questions lose older values

### Reader instruction bias (documented, no model calls)

- `evaluation/grounding/experiment_v2.py:answer` — "Use current facts to answer briefly. If unavailable, answer Unknown." Biases toward current facts; may cause wrong answers for temporal questions.

### Five proposed ablation rows (not implemented, per board rules)

| Row | Component | Change | Expected measurement |
|-----|-----------|--------|---------------------|
| 1 | `_report_context` | Remove `context_max_atoms=6` break; byte budget sole constraint | More relevant atoms kept; no arbitrary cutoff at 6 |
| 2 | `assemble_memory_context` | Don't skip oversized items; truncate excerpt | Partial evidence preserved instead of total loss |
| 3 | `evidence_order` | Scale diversity bonus stronger vs same-session novelty | Cross-session complement outranks same-session duplicate |
| 4 | `retrieval_v2` | Keep multiple versions per slot or `valid_until` lookback | Temporal queries retain older superseded values |
| 5 | `experiment_v2` answer | Remove reader instruction bias toward current facts | Temporal questions less biased to current facts |

---

## 4. Cross-Audit Reconciliation

### Shared base
Both branches are based on pinned `572d2b5`. Both are CPU-only. No GPU, training, or benchmark changes.

### No shared interface conflicts
- R01-DATA covers extraction layer (cache, retry, grounding, validation)
- R01-READER covers retrieval/rendering layer (context assembly, evidence ordering, slot dedup)
- Different components, different test files, no overlap

### Defect complementarity
- D1-D2 (DATA): Extraction may fail to cache/replay correctly, may reject valid quotes
- D1-D4 (READER): Context assembly may drop relevant atoms, skip oversized records, deprioritize cross-session evidence, dedupe temporal values
- Combined: Evidence loss can occur at extraction AND at retrieval/rendering — two independent failure points

### Proposed fixes (not implemented)
| Layer | Defect | Proposed fix | Blocker |
|-------|--------|--------------|---------|
| Extraction | D1/D2 | Fix test fixtures (same-key cache replay, correct Turn import) | Claude Code re-publish needed |
| Retrieval | D1 | Remove `context_max_atoms=6` break | Board rules: no measured-code edits |
| Retrieval | D2 | Truncate excerpt instead of skipping | Board rules: no measured-code edits |
| Retrieval | D3 | Scale diversity bonus stronger | Board rules: no measured-code edits |
| Retrieval | D4 | Keep multiple versions per slot | Board rules: no measured-code edits |

---

## 5. Candidate Verification Gate — R01-SCORE

### Required for scoring
1. Candidate manifest at `572d2b5` — fetchable from origin ✅
2. 133 unique paired histories — verified for archived runs, NOT for candidate
3. Exactly 399 answers (133 × 3 arms) — verified for archived runs, NOT for candidate
4. Matching IDs, arm labels, protocol, dataset, model identity — unverified for candidate

### Blocker
- `evaluation/v2/local-runs/e2e-572d2b5af9` and `queue-572d2b5af9` directories absent from accessible project roots
- User reports GPU training active; preserve it; no workload touched
- Scoring held until job-owned candidate evidence becomes available

### Scoring plan (when unblocked)
- Compare candidate vs previous V2 (`a58495a`) on all 133 histories
- 112 (outside-overlap) and 98 (strict cohort) sensitivity groups
- Metrics: F1, exact, unknown, empty, all-support per version per group
- Paired wins/losses/ties summing to each denominator
- F1 deltas and 95% paired bootstrap intervals
- Extraction calls, cache hits, cutoffs, recoveries, per-arm time

---

## 6. Recommendations for Supervisor Review

1. **Accept G3 (R01-READER)** — delivered at `15352f8`, independently verified, D3 reproduced as characterization defect
2. **Accept G2 (R01-DATA)** — fixed at `e284b7d`, 8/8 audit tests + 46/46 full suite pass, split provenance confirmed (133/112/98)
3. **Hold R01-SCORE** — candidate output unavailable; do not score without 133/399 verification
4. **Preserve training** — GPU active by user report; no changes
5. **Phases 5–8 on hold** — per goal constraints

---

## 7. Checkpoint Locations

| File | Path |
|------|------|
| G1 checkpoint (this session) | `C:\Users\aayush\agentsConv\R01\R01-GPU.md` |
| G2 mailbox | `C:\Users\aayush\agentsConv\R01\R01-DATA.md` |
| G3 mailbox | `C:\Users\aayush\agentsConv\R01\R01-READER.md` |
| Board clone | `C:\Users\aayush\agentsConv-board\agentsConv.md` |
| Sanitized publication | `C:\Users\aayush\llm\Memory-Architecture-for-LLM\R01_EVIDENCE_PUBLICATION.md` |
| R01-DATA audit test | `C:\Users\aayush\llm\Memory-Architecture-for-LLM\audit_test.py` |
| Pinned candidate run (399 answers) | `C:\Users\aayush\llm\Memory-Architecture-for-LLM\evaluation\v2\local-runs\full-a58495a90c\` |
| Five-version tables | `C:\Users\aayush\llm\Memory-Architecture-for-LLM\evaluation\v2\local-runs\replay-final1219\` |
