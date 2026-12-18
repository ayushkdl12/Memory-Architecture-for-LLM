# Phase 7 test results

Environment: Windows remote desktop, Python 3.15, disposable PostgreSQL 17
cluster on port 5433 (`DATABASE_URL=postgresql+psycopg2://postgres@localhost:5433/memory_phase3b_test`),
Ollama running locally. No result below is estimated.

## Commands executed

```powershell
# backend suite (fresh disposable database)
cd backend
$env:DATABASE_URL = 'postgresql+psycopg2://postgres@localhost:5433/memory_phase3b_test'
python -m pytest tests/ -q

# phase 3B evaluation tooling
cd ..
python -m pytest evaluation/phase3b/test_phase3b.py -q
```

## Results

| Suite | Result |
|---|---|
| Backend (`pytest tests/ -q`) | **91 passed, 2 skipped** |
| Phase 3B tooling (`pytest evaluation/phase3b/test_phase3b.py -q`) | **9 passed** |
| Frontend (`npm ci && npm run build`) | **Compiled successfully**, 12/12 static pages generated |

The two skips are ChromaDB-only tests (`chromadb` is not installed on this
machine); the NumPy vector path runs.

Progression during the phase (each after its fix): 66 → 69 → 70 → 73 → 74 →
77 → 79 → 84 → 91 passed.

## Coverage of the requested matrices

### Multi-user matrix

| # | Item | Status |
|---:|---|---|
| 1 | User A creates a memory | Covered by existing tests; token-derived owner in `create_atom` |
| 2 | User B cannot retrieve A's memory | `test_query_is_user_scoped_before_top_k`; router lists scoped in `test_sessions_and_documents_are_scoped` and `test_atoms_and_versions_are_listed_only_for_the_token_user` |
| 3 | B cannot modify A's memory | `test_cross_user_atom_update_delete_and_restore_are_rejected` (PATCH → 404) |
| 4 | B cannot delete A's memory | Same test (DELETE → 404, row unchanged) |
| 5 | B cannot restore A's memory | Same test (restore → 404) |
| 6 | A's retention sweep preserves B | `test_retention_sweep_does_not_touch_another_users_memories` plus the four service-level scoping tests |
| 7 | A's chat preserves B's archives | Chat passes the token user to every retention pass; covered at service level |
| 8 | A cannot read B's retrieval logs | `test_logs_are_scoped_through_their_owning_row` |
| 9 | A cannot read B's retention logs | Same test |
| 10 | A cannot access B's documents | `test_sessions_and_documents_are_scoped` (list, delete, study → 404) |
| 11 | Vector retrieval isolated | `test_query_is_user_scoped_before_top_k` |
| 12 | Session ownership validated | `test_sessions_and_documents_are_scoped` (get/rename/delete → 404) |
| 13 | Cross-user source associations rejected | Upload/check paths compare `doc.user_id`/`session.user_id` with the token user (reviewed; no dedicated cross-user upload test) |
| 14 | Evaluation users isolated | Phase 3B runner uses an isolated DB |
| 15 | Auth failures return appropriate responses | `test_token_is_required_and_client_cannot_choose_the_user` (401 for missing/invalid token, client id ignored) |

### Memory lifecycle matrix

| # | Item | Status |
|---:|---|---|
| 1–4 | Insert / reinforce / update / preserve versions | Existing `test_temporal.py` |
| 5–6 | Archive / restore eligible | `test_restore_eligibility_only_allows_archived_and_unexpired` |
| 7–11 | Withdraw, independent facts, expiry, pinned, RULE/CRITICAL | Existing retention/temporal tests |
| 12 | Dry-run purge | Purge supports `dry_run` (existing) |
| 13 | Authorized isolated test purge | `test_purge_is_disabled_by_default` |
| 14 | Vector consistency | Vector delete/upsert paths reviewed; provider test |
| 15 | Idempotent retry | Savepoint retry test |
| 16 | Concurrent update | `test_concurrent_insert_conflict_is_retried` (simulated) |

### Evaluation matrix

| # | Item | Status |
|---:|---|---|
| 1–6 | Resume, dataset/model/prompt/seed changes, interrupted recovery | `test_manifest_identity_blocks_incompatible_resume`, `test_drop_partial_tail_recovers_interrupted_rows` |
| 7–8 | Duplicate predictions / missing traces | Partial (manifest + per-case files) |
| 9 | Quote provenance | `test_quote_provenance_must_match_the_atoms_own_source` |
| 10 | Extraction call tracking | Route tests + extractor stats tests |
| 11 | Context budget | Existing `test_pack_utf8_units_enforces_768_byte_ceiling` |
| 12 | Reader/extractor separation | Config tests |
| 13 | Legacy experiment compatibility | `--history-policy none` and defaults preserved |
| 14–15 | No-memory isolation / no answer leakage | Existing audit checks |

## Not run in this phase

- Browser/API integration tests (the production build itself passed).
- Chroma provider tests (dependency not installed).
- True multi-process concurrency test.
