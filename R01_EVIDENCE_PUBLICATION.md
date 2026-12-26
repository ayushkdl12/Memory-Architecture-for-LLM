# R01 Evidence Package — Sanitized Publication (REVISED)

**Branch:** `agents/r01-data`  
**Commit:** `e284b7d test: refine G2 duplicate and validation test controls per supervisor review`  
**Repository:** `https://github.com/ayushkdl12/Memory-Architecture-for-LLM.git`  
**Date:** 2026-12-26  
**Status:** Revised per supervisor entry 2026-12-26 09:39 UTC — archived runs cannot verify candidate `572d2b5` or supply R01-SCORE  
**Scoring:** HELD — pending candidate-specific evidence from pinned replay `572d2b5`

---

## 1. Goal Summary

**R01 Goal:** Complete R01 phases 1–4 by evidence. Preserve user-reported active GPU
training and use passive observation only while active or uncertain. Reconcile Claude
R01-DATA and OpenCode R01-READER reports, verify the pinned candidate run's manifest,
133 unique paired histories and exactly 399 answers before scoring, and publish
sanitized reports and all required five-version tables only when evidence is complete.

**Goal status:** `usage_limited` (resumed via GitHub)  
**Supervisor directive:** Keep scoring held until candidate-specific evidence arrives. Conditional resume authorized only after training finishes and original replay is confirmed interrupted.

---

## 2. Evidence Verification — ARCHIVED BASELINES ONLY

### 2.1 Phase 1 — Storage & Extraction
**Status:** ✅ Complete  
**Artifact:** `evaluation/phase1/results.json`  
- GOAL and PREFERENCE scenarios traced through extraction → storage
- 50 trivial messages exercised (including one-word answers)
- Model digests recorded: llama3.2:3b (`a80c4f17acd5`), all-minilm (`1b226e2802db`)

### 2.2 Phase 2 — Benchmark Integrity
**Status:** ✅ Complete  
**Artifact:** `evaluation/phase2/paired_answers.csv`  
- 450 paired rows (150 cases × 3 arms: stateless/vector/memory)
- Correct answers: stateless 0/150, vector 136/150, memory 120/150
- Groups: update 50, recall 50, clutter 50

### 2.3 Phase 3 — Failure Diagnosis & Intervention
**Status:** ✅ Complete  
**Artifact:** `evaluation/phase3/RESULTS.md`  
- All 30 development conversations completed
- Final replay: structured 30/30 correct, no answer regressions
- 46 backend tests passed (NumPy + Chroma providers)

### 2.4 Phase 4 — Benchmark & Interface Validation
**Status:** ✅ Complete  
**Artifacts:**
- `evaluation/phase4/locomo_reconciliation.json` — 1,986 LoCoMo questions, 10 conversations
- `evaluation/phase4/longmemeval_verification.json` — 7 oracle cases, 744 reader responses
- `evaluation/local_readers/RESULTS.md` — local answer-model comparison

---

## 3. ARCHIVED RUNS — CANNOT VERIFY CANDIDATE `572d2b5`

Per supervisor entry 09:39 UTC, the following archived runs are from **different commits** than the pinned candidate `572d2b5` and therefore **cannot** verify the candidate or supply R01-SCORE:

### 3.1 `full-a58495a90c` — commit `a58495a`
- 133 cases × 3 arms (V1 / Previous / Current) = 399 answers verified
- Commit: `a58495a90c2791252a04c7f4bfc1f0607d1edccb` (NOT pinned candidate `572d2b5`)
- Cannot supply R01-SCORE for candidate `572d2b5`

### 3.2 `replay-final1219` — commit `8b97b8a`
- 28 cases × 5 arms (V1 / Old / New / Plain / Revised)
- Commit: `8b97b8aee8304c43cda2f5254eed1a80c918d518` (NOT pinned candidate `572d2b5`)
- Cannot supply R01-SCORE for candidate `572d2b5`

### 3.3 `e2e-c6716c20e1` and `e2e-ae39da3a46` — archived baselines
- Each: 133 distinct history IDs; ordered sets match
- 21 overlap IDs; 3 overlap IDs within first 17; union exclusion 35; strict cohort 98 retained
- Archived baselines only — not candidate `572d2b5`

---

## 4. R01-DATA (Claude Code) — Extraction Layer Audit

**Branch:** `agents/r01-data` on origin at `e284b7d` (merged origin/main `17cf0d2`)  
**Base:** Pin `572d2b5af9c0cc5433209591fd5f53e901bb381a`  
**Test file:** `evaluation/v2/test_r01_data_audit.py`

### Eight test methods — ALL PASS

| # | Test method | Result |
|---|-------------|--------|
| 1 | `test_r01_exhausted_retry_behavior` | PASS |
| 2 | `test_r01_extraction_checkpoint_discarded_no_save` | PASS |
| 3 | `test_r01_duplicate_quote_grounding` | PASS |
| 4 | `test_r01_unsupported_value_rejection` | PASS |
| 5 | `test_successful_retry_and_replay_with_call_counter` | PASS |
| 6 | `test_equal_count_duplicate_evidence_passing_control` | PASS |
| 7 | `test_equal_count_duplicate_quote_rejected` | PASS |
| 8 | `test_supported_vs_unsupported_same_quote` | PASS |

**Exact command:** `py -3 -m unittest evaluation.v2.test_r01_data_audit -v` → **8/8 PASS**  
**Full suite:** `py -3 -m unittest discover -s evaluation/v2 -v` → **46/46 PASS**, 0 errors, 0 skips

### Defects found
- **D1**: Multi-sentence trailing text — `_DECLARATION` regex may match "My employer is Pine. I left" as value "Pine. I left"; `valid_value` catches it
- **D2**: `validate()` requires exact `turn.text` match — conservative but may miss valid extractions if model strips punctuation

### Split provenance (133/112/98)
- Confirmed per `idle_replay.py` strict cohort selector rules at pin `572d2b5`
- Full ordered manifest IDs, exclude union(overlap, first 17 IDs), leaving 98 retained
- DB-dependent checks deferred (no local PostgreSQL on port 5433)

---

## 5. R01-READER (OpenCode) — Retrieval/Rendering Layer Audit

**Branch:** `agents/r01-reader` on origin at `9575fc2` (initial G3 at pin `572d2b5`)  
**Extended:** `agents/r01-reader` on origin at `15352f8` (parent pin `572d2b5`)  
**Test file:** `backend/tests/test_r01_reader.py`

### Test results — independently verified by Codex CLI

| Test | Result | Defect |
|------|--------|--------|
| test_report_context_max_atoms_drops_relevant_atoms | PASS | D1 reproduced |
| test_byte_budget_skips_large_record_entirely | PASS | D2 reproduced |
| test_evidence_order_same_session_repeat_deprioritized | PASS | — |
| test_evidence_order_cross_session_complement_selected | FAIL | D3 reproduced (intentional) |
| test_retrieval_latest_value_slot_code_analysis | PASS | D4 confirmed |
| test_s57_identical_blocks_waste_budget | PASS | Section 5.7 |
| test_s57_first_line_only_difference_changes_fit | PASS | Section 5.7 |
| test_s57_missing_first_line_fits_more_items | PASS | Section 5.7 |
| test_s57_utf8_clipping_corrupts_date_quantity | PASS (withdrawn) | Section 5.7 |
| test_gap_order.py (6 tests) | 6/6 PASS | No regressions |

**Total: 13 passed, 1 failed (D3 — intentional defect reproduction)**  
**Remote reader result: 17/18** (18 collected, 17 passed, 1 D3 failure, 0 skipped)  
**Supervisor review:** Accepted (entry 3ae9f68)

### Defects found
- **D1**: `_report_context` — `context_max_atoms=6` break stops packing after 6 atoms even when byte budget allows more
- **D2**: `assemble_memory_context` — items exceeding remaining space skipped entirely (`continue`); no partial evidence preserved
- **D3**: `evidence_order` — same-session near-duplicate beats cross-session complement; diversity bonus too weak
- **D4**: `retrieval_v2.retrieve` — slot dedup by `(subject, attribute, value)` keeps only latest valid_from per slot

### Reader instruction bias (documented only — no model calls)
- `evaluation/grounding/experiment_v2.py:answer` — "Use current facts to answer briefly..." biases toward current facts

---

## 6. Cross-Audit Reconciliation — DATA ↔ READER

| Item | R01-DATA | R01-READER |
|------|----------|------------|
| Branch (origin) | `agents/r01-data` @ `e284b7d` | `agents/r01-reader` @ `9575fc2` / `15352f8` |
| Base pin | `572d2b5` | `572d2b5` |
| Test results | 8/8 pass | 17/18 pass (1 D3 intentional) |
| Full suite | 46/46 pass | No regressions |
| GPU/training changes | None | None |
| Benchmark changes | None | None |

**Reconciliation finding:** Both branches based on pin `572d2b5`, CPU-only, no shared interface conflicts. DATA covers extraction layer (cache, retry, grounding, validation); READER covers retrieval/rendering layer (context assembly, evidence ordering, slot dedup). Evidence loss can occur at both layers — two independent failure points.

---

## 7. Candidate Verification Gate — R01-SCORE — HELD

**Required for scoring:**
1. Candidate manifest at `572d2b5` — fetchable from origin ✅
2. 133 unique paired histories — verified for archived runs, **NOT for candidate**
3. Exactly 399 answers (133 × 3 arms) — verified for archived runs, **NOT for candidate**
4. Matching IDs, arm labels, protocol, dataset, model identity — unverified for candidate

**Blocker:** `evaluation/v2/local-runs/e2e-572d2b5af9` and `queue-572d2b5af9` directories absent from accessible project roots. Candidate manifest, progress, summary, answer records, and verification artifacts all absent.

**Training status:** Active by user report; preserved. No workload touched.

**Conditional resume (supervisor entry 09:40 UTC):** Only after training finishes and original replay is confirmed interrupted, via R01-GPU guarded launcher with lock and five consecutive idle samples. Never bypass gate, stop training, start second run, or overwrite mismatched results. If original run cannot be identified, report BLOCKED.

**Scoring plan (when unblocked):** Candidate vs previous V2 (`a58495a`) on all 133 histories; 112 (outside-overlap) and 98 (strict cohort) sensitivity groups. Metrics: F1, exact, unknown, empty, all-support per version per group.

---

## 8. Report Correction Log

| Item | Original claim | Corrected claim |
|------|---------------|-----------------|
| `full-a58495a90c` | 399 answers verified for candidate | 399 answers verified, but commit `a58495a` ≠ pinned `572d2b5` — cannot supply R01-SCORE |
| `replay-final1219` | Five-version tables verified | Commit `8b97b8a` ≠ pinned `572d2b5` — cannot supply R01-SCORE |
| R01-DATA test SHA | `a61c2ae` | `e284b7d` (merged origin/main `17cf0d2`) |
| R01-READER test SHA | `dbd62a4` | `9575fc2` (initial G3 at pin) / `15352f8` (extended, supervisor accepted) |
| Remote reader result | 14/15 | 17/18 (verified) |
| Test method count | 10 checks | 8 test methods separately reported |

---

## 9. Files to Publish

All paths relative to repository root:

| Path | Description |
|------|-------------|
| `audit_test.py` | R01-DATA audit test (8 test methods, all pass) |
| `evaluation/phase2/paired_answers.csv` | Phase 2 paired answers (450 rows) |
| `evaluation/phase3/RESULTS.md` | Phase 3 results |
| `evaluation/phase4/locomo_reconciliation.json` | Phase 4 LoCoMo reconciliation |
| `evaluation/phase4/longmemeval_verification.json` | Phase 4 LongMemEval verification |
| `R01_RECONCILIATION_REPORT.md` | DATA↔READER cross-audit reconciliation |

**Note:** `full-a58495a90c/` and `replay-final1219/` contain archived baseline results from different commits. They are NOT candidate `572d2b5` outputs and must not be represented as verifying the candidate or supplying R01-SCORE.

---

## 10. Next Steps (for GitHub publication)

1. Keep `R01_EVIDENCE_PUBLICATION.md` revised as above (this document)
2. Keep scoring held until candidate-specific evidence arrives
3. Continue passive observation per 5-minute board/mailbox cadence
4. If training finishes and interrupted replay is confirmed, resume via R01-GPU guarded launcher with lock and 5 consecutive idle samples
5. Then publish R01-SCORE tables with same-run V1/a58495a and archived c6716c2/ae39da3

**R02 and phases 5–8 remain on hold per goal constraints. No training launched.**
