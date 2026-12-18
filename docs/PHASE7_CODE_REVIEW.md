# Phase 7 code review

Branch: `codex/phase7-memory-stabilization` · Starting commit: `b1d3e39`
(origin/main at the time the branch was created; main has since advanced to
`9b61190`, which contains the manual-evaluation package only).

Each entry: issue, severity, location, root cause, fix, regression test,
verification, remaining limitation.

## 7A.1 Cross-user permanent memory deletion (P0)

- **Location:** `backend/app/services/retention.py:purge_expired_archives`,
  called from `backend/app/routers/chat.py` (every chat turn) and
  `backend/app/routers/memory.py` (retention sweep).
- **Root cause:** the purge query selected ARCHIVED atoms of *all* users and
  the request paths passed no user filter, so one user's chat could
  permanently delete another user's memories (and their fact versions).
- **Fix:** `user_id` filter on the purge; request-scoped callers pass the
  authenticated/demo user; startup maintenance stays global by design.
- **Test:** `test_purge_expired_archives_is_user_scoped`.
- **Verified:** backend suite green.
- **Limitation:** the application still has no authentication layer, so
  "user" is the single demo user in the API; the service-level isolation is
  ready for a real identity dependency.

## 7A.2 User-scoped retention passes (P0)

- **Location:** `retention.py` (`expire_due_atoms`, `auto_archive`,
  `archive_idle_sessions`), `routers/chat.py`.
- **Root cause:** expire/auto-archive were global; idle-session archiving was
  hardcoded to the demo user.
- **Fix:** optional `user_id` on all three; the chat turn passes the
  requesting user; `main.py` boot maintenance remains global.
- **Tests:** `test_expire_due_atoms_is_user_scoped`,
  `test_auto_archive_is_user_scoped`,
  `test_archive_idle_sessions_is_user_scoped`.

## 7A.3 Vector storage isolation (P0)

- **Location:** `backend/app/vectorstore.py`, `services/retrieval.py`,
  upsert sites in `routers/chat.py`, `routers/memory.py`, `main.py`.
- **Root cause:** no user ownership in the index; `query()` ranked globally,
  so another user's closer vectors could displace the caller's candidates.
- **Fix:** metadata stores `user_id`; `query(..., user_id=...)` filters
  *before* top-k (NumPy selects eligible rows first, Chroma uses a
  server-side `where`); `RetrievalEngine` passes the requester.
- **Test:** `test_query_is_user_scoped_before_top_k` (both providers).
- **Limitation:** the Chroma test skips because `chromadb` is not installed
  on this machine, so only the NumPy provider was executed here.

## 7A.4 Permanent deletion disabled by default (P0)

- **Fix:** `RETENTION_PURGE_ENABLED` (default `False`) gates
  `purge_expired_archives`; explicit maintenance/tests can pass
  `allow_when_disabled=True`.
- **Test:** `test_purge_is_disabled_by_default`.

## 7A.5 Archive timestamp separate from fact history (P0)

- **Location:** `models.MemoryAtom.archived_at`, `db/schema.sql`, all archive
  paths, the purge grace calculation.
- **Root cause:** the grace period was measured from `valid_until`, which
  records when a fact stopped being true, not when it was archived.
- **Fix:** `archived_at` is set on every transition to ARCHIVED; purge uses
  it first, with legacy fallbacks.
- **Test:** `test_purge_measures_grace_from_archived_at`.

## 7A.6 Safe restoration (P0)

- **Location:** `retention.restore_eligibility`, `routers/memory.py:restore_atom`.
- **Fix:** restore refuses superseded/withdrawn versions and expired atoms
  (409), clears `archived_at`, keeps the existing active-version conflict
  handling.
- **Test:** `test_restore_eligibility_only_allows_archived_and_unexpired`.

## 7A.7 Server-side user identity (P0)

- **Location:** `app/auth.py`, `config.py` (`auth_mode`, `auth_tokens`) and all
  routers (`memory`, `sessions`, `documents`, `settings`, `chat`).
- **Root cause:** every router called `demo_user_id()` directly, so there was
  no authenticated identity to scope requests by; client-supplied ids could
  not be trusted and the router-level multi-user matrix could not run.
- **Fix:** `current_user_id` FastAPI dependency. `demo` mode preserves the
  single-user app; `token` mode requires `Authorization: Bearer <token>` and
  maps it to a user UUID from the server-held `AUTH_TOKENS` (constant-time
  lookup). The identity is never read from the body/query/headers. All routers
  now depend on it; ownership is checked for atoms, sessions, documents and
  settings; logs and summaries are scoped through their owning rows; sweep and
  chat retention passes use the same identity. `get_or_create_user` creates
  the FK row for a newly seen token. The service-level demo fallbacks stay
  for maintenance paths only.
- **Tests:** `test_auth.py` (5) and `test_multi_user_router.py` (7):
  missing/invalid tokens return 401, a client-supplied `X-User-Id` is ignored,
  lists are per-user, cross-user PATCH/DELETE/restore/versions return 404,
  logs/summary are isolated, sessions/documents/settings are private, and a
  sweep for A leaves B's expired atom active.
- **Limitation:** token mode is a minimal server-held static token map; there
  is no password/OAuth flow, token rotation or expiry. It is enough to run the
  isolation matrix, not a production login system.

## 7A.8 Concurrent memory updates (P1)

- **Location:** `services/temporal.py`.
- **Fix:** `_find_active` locks the active row (`FOR UPDATE`);
  `process_atoms` runs each atom in a savepoint and retries once after a
  unique-index race, converging on the committed version.
- **Test:** `test_concurrent_insert_conflict_is_retried`.
- **Limitation:** the retry is exercised with a simulated conflict; a true
  two-connection race is not reproduced in the suite.

## 7B.1 Evaluation checkpointing and fingerprints (P0)

- **Location:** `evaluation/phase3b/four_arm_runner.py`.
- **Fix:** atomic `manifest.json` (data/code/models/prompts/decoding),
  resume refused on mismatch, torn-line recovery, per-case fsync.
- **Tests:** `test_manifest_identity_blocks_incompatible_resume`,
  `test_drop_partial_tail_recovers_interrupted_rows`.

## 7B.2 Extraction context aligned with production (P1)

- **Fix:** per-session chronological history (last 6 turns) passed to the
  extractor; `--history-policy session|none`; recorded in the manifest and
  each ingestion trace.
- **Verification:** compile + suites; the context itself only runs in
  DB-bound runs, which the trace fields make auditable.

## 7B.3 Quotation provenance (P1)

- **Fix:** each `memory_quotes` line is checked against its *own* atom
  (identified by value), the quote must appear in the source turns, and
  "unavailable" is only accepted when the atom has no quote.
- **Test:** `test_quote_provenance_must_match_the_atoms_own_source`.
- **Limitation:** historical traces store only value/quote per atom, so
  memory-id/message-id/session checks are impossible on them.

## 7B.4 Extraction instrumentation (P1)

- **Fix:** real counters from `MemoryExtractor.extract(stats=...)`; route
  classification from counters (`withdrawal`, `llm_failure`, `rules_only`,
  `no_extraction_needed`, `hybrid`, `llm_only`, `llm_zero_atoms`).
- **Tests:** route table, deterministic-only, LLM-with-zero-atoms,
  withdrawal short-circuit.

## 7B.5 Multi-model configuration (P1)

- **Fix:** `OLLAMA_EXTRACTOR_MODEL` / `OLLAMA_READER_MODEL` with
  `OLLAMA_CHAT_MODEL` fallback, `extraction_llm()` in the runner, resolved
  models recorded in the manifest.
- **Tests:** `test_role_models_fall_back_to_chat_model`,
  `test_role_models_override_independently`.

## Open findings (not resolved here)

- **P0 Production authentication:** token mode uses a static server-held map
  (`AUTH_TOKENS`). There is no password/OAuth login, token rotation, expiry
  or per-token scoping beyond the mapped UUID. Deployments must supply their
  own identity provider or extend this dependency.
- **P1 Frontend API integration:** the Next.js production build compiles and
  prerenders all 12 routes; no browser/API integration test was run. The
  frontend also needs to send `Authorization: Bearer ...` when `AUTH_MODE=token`.
- **P1 RetrievalEngine router case:** the endpoint-level cross-user search
  request needs a bearer token and an LLM stub; vector query isolation itself
  is covered by `test_query_is_user_scoped_before_top_k`.
- **P2 Chroma provider:** unverified locally (dependency absent).
