# Phase 7 handoff

## Revisions

- Starting revision: `b1d3e39` (origin/main when the branch was created).
- Implementation head: see `git log --oneline origin/main..codex/phase7-memory-stabilization`
  (earlier `bd9c509` model config, `5f6d4f6` docs, then authentication and
  its documentation update).
- Remote branch: `codex/phase7-memory-stabilization` on
  https://github.com/ayushkdl12/Memory-Architecture-for-LLM
- Pull request: none yet. `gh` is not authenticated on this machine, so the
  draft PR must be created after `gh auth login` (blocked on the user).

## Commits

```
3f6d3c9 fix(retention): never purge another user's memories from a request
f9464d8 fix(retention): scope every chat-turn retention pass to the user
d7a3e74 fix(vector): scope retrieval to the user before top-k in both stores
a895310 fix(memory-lifecycle): gate permanent purge, add archive timestamp, restrict restore
d768a98 fix(eval): reproducible run manifest and safe resume in four-arm runner
1766c36 fix(temporal): serialize concurrent updates and retry insert races
5359c66 fix(eval): give extraction the same session history as production chat
1b535a8 fix(audit): verify each quotation against its own atom, not the quote pool
c4151b1 fix(eval): instrument real extraction calls instead of inferring from atoms
bd9c509 feat(config): independent extractor, reader and embedding models
5f6d4f6 docs: record Phase 7 review, test results, migration and handoff
a490b30 feat(auth): server-side user identity and router-level isolation
```

## Status

| Area | Status |
|---|---|
| Cross-user permanent purge | Implemented and verified |
| Chat-turn retention scoping | Implemented and verified |
| Vector-store user isolation | Implemented and verified (NumPy); Chroma implemented but unverified |
| Purge disabled by default | Implemented and verified |
| Archive timestamp | Implemented and verified |
| Restore eligibility | Implemented and verified |
| Concurrent updates | Implemented and verified (simulated conflict) |
| Evaluation manifest / resume | Implemented and verified |
| Production-aligned extraction history | Implemented; DB-bound behavior not exercised in tests |
| Quote provenance | Implemented and verified (value-level; ID-level impossible on legacy traces) |
| Extraction instrumentation | Implemented and verified |
| Independent model roles | Implemented and verified |
| Authentication / user identity | Implemented (`demo` and static-token modes) and verified |
| Router-level multi-user matrix | 7 dedicated tests executed; see `test_multi_user_router.py` |
| Frontend build / integration | Production build verified (12 routes); browser/API integration pending |
| Astra independent review | Blocked (external reviewer) |

## Test evidence

- Backend: 91 passed, 2 skipped (`pytest tests/ -q`).
- Phase 3B tooling: 9 passed.
- Multi-user router tests: 7 passed (`tests/test_multi_user_router.py`).
- Details and matrix coverage: `docs/PHASE7_TEST_RESULTS.md`.

## Independent review instructions

1. `git fetch origin && git worktree add ../review origin/codex/phase7-memory-stabilization`
2. Read `docs/PHASE7_CODE_REVIEW.md` and diff against `origin/main`.
3. Start a disposable PostgreSQL database, apply
   `docs/PHASE7_MIGRATION.md`, and run the suites in
   `docs/PHASE7_TEST_RESULTS.md`.
4. Focus on: static-token auth (no login/rotation); Chroma provider unverified;
   the value-level quote check on legacy traces; the simulated concurrency test.
5. Do not merge to main until the review gate passes.

## Known limitations

- Authentication is a static server-held token map, not a production login;
  no token rotation or expiry. Demo mode remains the default and is
  single-user by design.
- `chromadb` is not installed here, so the Chroma code path is reviewed but
  not executed.
- The frontend was not built or tested in this phase.
- Permanent purge remains disabled by default; enabling it is a deliberate
  deployment decision.
