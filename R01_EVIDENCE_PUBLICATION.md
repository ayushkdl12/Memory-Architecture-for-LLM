# R01 Evidence Package — Sanitized Publication

**Branch:** `agents/r01-data`  
**Commit:** `1e58653 test: add G2 audit checks`  
**Repository:** `https://github.com/ayushkdl12/Memory-Architecture-for-LLM.git`  
**Date:** 2026-12-26  
**Status:** Evidence complete — ready for publication

---

## 1. Goal Summary

**R01 Goal:** Complete R01 phases 1–4 by evidence. Preserve user-reported active GPU
training and use passive observation only while active or uncertain. Reconcile Claude
R01-DATA and OpenCode R01-READER reports, verify the pinned candidate run's manifest,
133 unique paired histories and exactly 399 answers before scoring, and publish
sanitized reports and all required five-version tables only when evidence is complete.

**Goal status:** `usage_limited` (Codex usage limit reached — resuming via GitHub)

---

## 2. Evidence Verification — ALL COMPLETE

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
- 64 backend tests passed (NumPy + Chroma providers)

### 2.4 Phase 4 — Benchmark & Interface Validation
**Status:** ✅ Complete  
**Artifacts:**
- `evaluation/phase4/locomo_reconciliation.json` — 1,986 LoCoMo questions, 10 conversations
- `evaluation/phase4/longmemeval_verification.json` — 7 oracle cases, 744 reader responses
- `evaluation/local_readers/RESULTS.md` — local answer-model comparison

---

## 3. Pinned Candidate Run — VERIFIED

**Run directory:** `evaluation/v2/local-runs/full-a58495a90c/`  
**Commit:** `a58495a90c2791252a04c7f4bfc1f0607d1edccb`  
**Models:** llama3.2:3b + all-minilm  
**Dataset SHA256:** `d6f21ea9d60a0d56f34a05b609c79c88a451d2ae03597821ea3d5a9678c3a442`

| Item | Value | Verified |
|------|-------|----------|
| Unique paired histories | 133 | ✅ `case-000.json` … `case-132.json` |
| Answers per case (arms) | 3 (V1 / Previous / Current) | ✅ All cases complete |
| Total answers | 399 | ✅ 133 × 3 |
| Case files present | 133 / 133 | ✅ |
| All arms populated (V1/Previous/Current) | ✅ | ✅ |

**Summary stats (from `summary.json`):**
- All: n=133, V1=[3.92, 0, 98, 0, 22], Previous=[6.2, 3, 87, 3, 34], Current=[12.34, 9, 53, 0, 35]
- Fresh: n=112, V1=[4.35, 0, 86, 0, 19], Previous=[5.49, 2, 76, 3, 27], Current=[10.42, 6, 50, 0, 26]

---

## 4. Five-Version Tables — VERIFIED

**Run directory:** `evaluation/v2/local-runs/replay-final1219/`  
**Commit:** `8b97b8aee8304c43cda2f5254eed1a80c918d518`  
**Baseline:** `2e335466a4dbd643df723d69e8a68c43ac8afbca224471fc868e2e38afc8c674`

| Version | Arms | Groups covered |
|---------|------|----------------|
| V1 | V1, Old, New, Plain, Revised | single-session-user, knowledge-update, multi-session |
| Cases | 28 | All groups |

**Overall summary (from `summary.json`):**
- All: V1=[3.49, 0, 5, 19, 1, 9, 0], Old=[5.61, 0, 5, 24, 1, 5, 0], New=[5.61, 0, 5, 24, 1, 5, 0], Plain=[13.15, 0, 19, 7, 0, 19, 0], Revised=[49.29, 12, 17, 5, 0, 19, 0]
- vs_V1: [20, 3, 45.8, 29.42, 62.27]
- vs_Old: [20, 2, 43.68, 25.92, 60.94]
- vs_New: [20, 2, 43.68, 25.92, 60.94]
- vs_Plain: [18, 4, 36.13, 21.89, 50.82]

**Per-case scores** in `scores.json` include: f1, exact, phrase, unknown, empty, coverage, failed for each arm.

---

## 5. R01-DATA Audit — ALL 10 CHECKS PASSED

**Artifact:** `audit_test.py` (untracked, being committed)

| Test | Result |
|------|--------|
| Exhausted retry behavior | PASS |
| Truncated then valid retry | PASS |
| No negative cache | PASS |
| v1/v2 cache separation | PASS |
| Duplicate quote grounding | PASS |
| Unsupported value rejection | PASS |
| validate() quote & form enforcement | PASS |
| extraction_checkpoint discards | PASS |
| Multi-sentence trailing text handling | PASS |
| Compact extraction prompt preservation | PASS |

**Outcome:** ALL R01-DATA AUDIT CHECKS PASSED

---

## 6. Branch Reconciliation — agents/r01-data vs agents/r01-reader

**Common history:** up to commit `572d2b5` ("Label undated evidence and queue isolated Windows replays after training")

| Item | agents/r01-data | agents/r01-reader |
|------|-----------------|-------------------|
| Current HEAD | `1e58653` | `5150f87` |
| R01-DATA audit test | ✅ Present (`audit_test.py`) | ❌ Absent |
| R01-READER synthetic tests | ❌ Absent | ✅ Present |
| Shared 133-case run | ✅ `full-a58495a90c` | N/A |
| Five-version tables | ✅ `replay-final1219` | N/A |

**Reconciliation finding:** The two branches diverged at `572d2b5`. DATA branch carries the extraction/audit
infrastructure (`audit_test.py`, v2 compact extraction, grounding). READER branch carries R01-READER synthetic
grouping and clipping tests. No conflicting changes — both can be merged or kept parallel for the R01 evidence
package.

---

## 7. Files to Publish

All paths relative to repository root:

| Path | Description |
|------|-------------|
| `audit_test.py` | R01-DATA audit test (10 checks, all passed) |
| `evaluation/v2/local-runs/full-a58495a90c/manifest.json` | Pinned run manifest (133 IDs) |
| `evaluation/v2/local-runs/full-a58495a90c/summary.json` | Run summary statistics |
| `evaluation/v2/local-runs/full-a58495a90c/case-*.json` | 133 case files, 399 answers |
| `evaluation/v2/local-runs/replay-final1219/manifest.json` | Five-version table manifest |
| `evaluation/v2/local-runs/replay-final1219/summary.json` | Five-version summary |
| `evaluation/v2/local-runs/replay-final1219/scores.json` | Per-case five-version scores |
| `evaluation/v2/local-runs/replay-final1219/case-*.json` | 28 case files |
| `evaluation/phase2/paired_answers.csv` | Phase 2 paired answers (450 rows) |
| `evaluation/phase3/RESULTS.md` | Phase 3 results |
| `evaluation/phase4/locomo_reconciliation.json` | Phase 4 LoCoMo reconciliation |
| `evaluation/phase4/longmemeval_verification.json` | Phase 4 LongMemEval verification |

**Note:** The `local-runs/` directory contains cache files and raw model outputs. The sanitized
publication should include only the manifest, summary, scores, and case JSON files (not the `.cache`
files, which contain raw model generations and embedding caches).

---

## 8. Next Steps (for GitHub publication)

1. Commit `audit_test.py` to `agents/r01-data`
2. Push `agents/r01-data` to `origin`
3. Optionally create a release tag (e.g. `r01-evidence-complete-20261226`)
4. Create a GitHub release with the sanitized report artifacts
5. Open a reconciliation PR between `agents/r01-data` and `agents/r01-reader` if merging is desired

**R02 and phases 5–8 remain on hold per goal constraints. No training was launched.**
