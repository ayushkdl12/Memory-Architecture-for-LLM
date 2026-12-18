# Phase 7 migration notes

## Schema change (required for existing databases)

`memory_atoms` gains one nullable column:

```sql
ALTER TABLE memory_atoms
    ADD COLUMN IF NOT EXISTS archived_at TIMESTAMPTZ;
```

- `archived_at` records when an atom entered `ARCHIVED`. The permanent-purge
  grace period is measured from it, never from `valid_until` (fact history).
- The application creates tables with `Base.metadata.create_all`, which does
  **not** alter existing tables. A fresh database gets the column
  automatically; an existing one needs the statement above.
- Optional backfill of legacy archived rows (approximation, clearly labeled):

```sql
UPDATE memory_atoms
   SET archived_at = COALESCE(valid_until, updated_at)
 WHERE retention_status = 'ARCHIVED'
   AND archived_at IS NULL;
```

- Idempotent: re-running the `ALTER`/`UPDATE` is safe.
- Rollback: `ALTER TABLE memory_atoms DROP COLUMN IF EXISTS archived_at;`
  (nothing depends on the column once the code is rolled back).

Verified on a disposable PostgreSQL 17 cluster: drop database, recreate,
run the test suite (79 passed, 2 skipped).

## New / changed environment variables

| Variable | Default | Meaning |
|---|---|---|
| `RETENTION_PURGE_ENABLED` | `false` | Permanent deletion of archived memories. Off until explicitly enabled. |
| `AUTH_MODE` | `demo` | `demo` keeps the single-user app; `token` requires a bearer token. |
| `AUTH_TOKENS` | empty | `token:user-uuid,token2:user-uuid2` server-side map used only in `token` mode. |
| `OLLAMA_EXTRACTOR_MODEL` | empty → `OLLAMA_CHAT_MODEL` | Model used for memory extraction. |
| `OLLAMA_READER_MODEL` | empty → `OLLAMA_CHAT_MODEL` | Model used to answer (evaluation runner default). |
| `OLLAMA_EMBED_MODEL` | `all-minilm` | Unchanged: the single embedding model. |

## Behavior changes to announce

- Permanent purge no longer runs as a side effect of a chat turn unless
  `RETENTION_PURGE_ENABLED=true`. Archiving and expiry are unaffected.
- `POST /memory/atoms/{id}/restore` now returns **409** for superseded,
  withdrawn, ignored or expired atoms; only eligible archived memories are
  restored.
- With `AUTH_MODE=token`, every API request needs `Authorization: Bearer ...`;
  missing/invalid tokens get **401** and ids supplied by the client are ignored.
  Frontend clients must be updated to send the header.

## Vector index

No vector schema change is required: `user_id` is written into each record's
metadata on the next upsert. To make isolation effective immediately for an
existing index, rebuild it:

1. Stop the backend.
2. Keep a backup of `backend/.vectorstore/`.
3. Delete the store (or start it empty) and let atoms be re-upserted:
   restarting runs boot retention, and any restored/updated atom is
   re-embedded automatically. A scripted re-embed can iterate
   `MemoryAtom` rows and call `_embed(row)`.
4. Verify `records.json` metadata contains `user_id` for every entry.

## Windows remote desktop

```powershell
git fetch origin
git switch codex/phase7-memory-stabilization   # or main after merge
# apply the SQL above to the application database (psql / pgAdmin)
$env:RETENTION_PURGE_ENABLED = "false"          # keep off unless intended
```

## macOS development machine

```bash
git fetch origin
git switch codex/phase7-memory-stabilization
psql "$DATABASE_URL" -c "ALTER TABLE memory_atoms ADD COLUMN IF NOT EXISTS archived_at TIMESTAMPTZ;"
```

A real migration must be validated on a disposable copy first; never run the
purge or a destructive reset against the live application database.
