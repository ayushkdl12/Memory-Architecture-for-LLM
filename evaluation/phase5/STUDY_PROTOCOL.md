# Phase 5 — Blinded Human Evaluation & Developer Inspector Pilot

**Status:** Materials ready, human study pending.  
*(No human ratings, developer timings, kappa values, or commercial adoption claims have been fabricated.)*

---

## Part A — 72-Reply Controlled Study (`evaluation/controlled/`)

### Audit Summary
- `reviewer-1.csv` and `reviewer-2.csv` each contain **72** anonymized rows (`8` conversations × `3` request kinds × `3` arms) with identical underlying `(history, request, reply)` sets (`68` unique strings due to identical `"Unknown"` replies across arms) and **0** leaked system/model/score hints.
- **Privacy & Blinding:** Reviewers receive only their own CSV and `evaluation/controlled/REVIEW.md`. `private_blind_key` and `report.py` stay private until both sheets are locked.
- **Missing Labels & Validation:** `report.py` validates immutable `history`/`request`/`reply`, integer range `1–3`, complete 72-row coverage, and requires a non-empty `notes` explanation for any score of `1`. Missing ratings are never inferred.
- **Proposed MCS Definition (Pending Owner Sign-Off):** Memory Consistency Score (MCS) = per-system mean of `factual_consistency` (1–3) on memory-dependent requests (`current` and `initiative`), reported alongside the full 4-dimension table and linearly weighted Cohen's kappa.
- **Private Analysis Command (after both sheets are locked):**
  ```sh
  python3 evaluation/controlled/report.py --ratings /private/path/reviewer-1.csv /private/path/reviewer-2.csv --private-output /private/path/controlled-private-summary.json
  ```

---

## Part B — Phase 3B 120-Reply Blinded Study (`evaluation/phase5/prepare_phase3b_review.py`)

- Generates separate randomized packets (`30` conversations × `4` arms = `120` replies per reviewer) with `private_blind_key.json` kept strictly outside `frontend/public/`.
- Reviewers score `current_value_correct`, `stale_assertion`, `wrong_person_assertion`, `unsupported_assertion`, and `appropriate_abstention` separately (never pooled with the 72-reply study).

---

## Part C — Developer Inspector Feasibility Pilot (3–5 Developers)

### Synthetic Incident Cards (Independently Established Causes)
Each participant diagnoses two matched incidents in **ordinary JSON/server logs** and two matched incidents in the **Memory Inspector**, with **10-minute** time limit per incident and counterbalanced order:

| Incident ID | Failure Stage | Symptom | Established Root Cause |
|---|---|---|---|
| `INC-01` | Extraction loss | Assistant misses user's stated allergy | Deterministic/LLM extractor skipped clause |
| `INC-02` | Erroneous supersession | Assistant forgets backup preference | Incompatible attribute collision closed active atom |
| `INC-03` | Poor retrieval | Correct atom exists but not retrieved | Cosine similarity below `0.12` threshold |
| `INC-04` | Missing prompt evidence | Atom retrieved in top-8 but absent from prompt | Displaced by `768`-byte context ceiling |
| `INC-05` | Reader misuse | Current atom present in prompt, wrong answer | Reader (`llama3.2:3b`) echoed superseded/distractor text |

### Counterbalancing Schedule (4 Developers, Latin Square)
- **Dev 1:** Logs (`INC-01, INC-03`) → Inspector (`INC-02, INC-04`)
- **Dev 2:** Inspector (`INC-01, INC-03`) → Logs (`INC-02, INC-04`)
- **Dev 3:** Logs (`INC-02, INC-04`) → Inspector (`INC-01, INC-03`)
- **Dev 4:** Inspector (`INC-02, INC-04`) → Logs (`INC-01, INC-03`)
- *(Optional Dev 5 uses `INC-05` paired with `INC-01`)*

### Private Logging Fields
`participant_id`, `tool_condition` (`logs` | `inspector`), `incident_id`, `time_to_diagnosis_sec`, `diagnosis_correct` (`bool`), `timed_out` (`bool`), `misleading_explanation` (`bool`), `confidence_1_to_5`, `integration_friction_notes`, `recent_real_incident_reported`, `voluntary_repeat_use` (`bool`).
