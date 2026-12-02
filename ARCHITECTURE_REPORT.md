# Memory Agent architecture report

**Historical review.** This file describes the checkout before the memory and document-study update. The current backend also mounts document and schema routes and defines eleven tables. See [the README](README.md) for the current setup.

Memory Agent is a single-user chat application that remembers selected information across conversations. PostgreSQL holds the conversations and the authoritative memory records. A separate vector index helps find relevant records for each reply. The dashboard exposes the facts and their histories, so a user can inspect what the assistant remembered and when it changed.

## How one conversation turn works

1. The Next.js chat page posts the current text, conversation history, optional session ID, and optional expiry to FastAPI. Next.js forwards same-origin API calls to port 8001.
2. The chat handler resolves the demo user, opens or resumes a session, and records the user message. It reactivates eligible memories from a resumed session and applies expiry, age, score, and idle-session policies.
3. The extractor asks the configured LLM for structured memory atoms and normalizes their fields. Each atom has a type, subject, attribute, value, and readable content. Low-confidence memories can enter the store as tentative.
4. The temporal manager looks up the current subject and attribute for the user. An exact repeat can reinforce confidence. A changed versioned fact closes the old record and links it to its successor. Distinct events can accumulate. This is how a new conversation can recall a changed employer and the dashboard can still show the previous employer.
5. After committing the memory changes, the handler indexes the new records and removes superseded vectors. Retrieval embeds the question, asks for eight candidates, checks similarity and current user ownership and validity in PostgreSQL, filters goals by task relevance, then sorts by priority, recency, and similarity. It increments access counts and logs the selection.
6. The prompt combines custom instructions, a size-limited memory block, client-supplied conversation history, and optional web search results. The response streams as server-sent events. The assistant message is saved when generation finishes. The final event lists retrieved memories. Those chips describe retrieval candidates selected by the pipeline. The prompt builder can include fewer because of its size limits.

## Storage and lifecycle

| Responsibility | PostgreSQL tables |
|---|---|
| Conversation ownership and transcript | users, chat_sessions, messages |
| Memories and their changes over time | memory_atoms, fact_versions |
| Evidence of retrieval, retention decisions, and web search | retrieval_logs, retention_logs, search_logs |
| Per-user instructions | user_settings |

The SQL schema defines nine tables, a partial unique index for active versioned facts, timestamp triggers, and an active-memory view. The application also calls SQLAlchemy create_all during database initialization. That creates missing ORM tables. SQL-only objects such as the view and triggers require the DDL. Existing tables need separate handling for schema changes.

The default model provider is local Ollama. Gemini is configurable. The default NumPy index persists records and embeddings under backend/.vectorstore, with Chroma available through the vector-store interface. A memory can therefore exist in SQL without a searchable vector if indexing fails after the SQL commit. Retrieval checks SQL validity to keep closed records out of the prompt, but that check cannot recover a missing vector.

Retention runs on application startup, during chat, and through a dashboard sweep. It considers user-set expiry, priority, access, age, and session inactivity. Pinning protects memories. Returning to an idle conversation can restore memories archived for inactivity. The archive reason matters because expired memories should stay archived.

## User interfaces and supporting tools

- **Chat** handles sessions, streamed replies, custom instructions, browser speech input and output, markdown, code previews, and indicators for memory and web search.
- **Memory dashboard** reads the API to inspect and manage atoms, version history, and audit logs. It also exposes pinning, restoration, and retention controls.
- **Knowledge graph** embeds a static explorer in the dashboard. The generator reads demo seed and LoCoMo data and writes snapshots into both knowledge-graph and frontend/public/knowledge-graph. A chat changes live memory immediately after commit. The graph continues to show the exported dataset until regenerated.
- **Data and documentation** include a demo SQL seed, machine-readable fixtures, LoCoMo conversation data, a profile DOCX, database design notes, and generated HTML diagrams. The scripts provide separate paths for generating examples, importing memories, and building visual documentation.
- **Tests** cover extraction normalization, temporal changes, retention and reactivation, streamed chat, search, settings, expiry, pinning, and Ollama integration. Some tests use service doubles. Database fixtures connect to the configured PostgreSQL database, and snapshot-based cleanup can delete rows added concurrently by another process.

## Differences between the README and the implementation

| README description | Evidence in this checkout |
|---|---|
| Twelve database tables | Both db/schema.sql and backend/app/models.py define nine. |
| Photo upload and document upload with retrieval | The application mounts chat, sessions, memory, and settings routers. No media or document upload router is present. The frontend proxy has a media rewrite and the provider has vision support, but those pieces do not supply an upload endpoint. Retrieval explicitly skips document-chunk IDs. |
| Importing a profile DOCX | A separate offline script reads the profile and posts structured atoms to the memory API. This path is implemented independently of chat attachments. |
| Applying SQL or using automatic schema creation | The SQL file installs database objects beyond the ORM's automatic table creation. The two setup paths yield different database capabilities. |

## Review scope

Static review of the checkout, including application code, SQL, scripts, tests, frontend assets, project documentation, fixtures, and local tooling manifests. The inventory below groups the project files by directory. Installed dependencies, build output, caches, Git internals, operating-system metadata, and private environment values are outside the source inventory. Local vector files are runtime data. No services, imports, retention sweeps, or tests were run against the configured database.

## File inventory

### Project root

- [.gitignore](.gitignore)
- [README.md](README.md)

### .kilo

- [.gitignore](.kilo/.gitignore)
- [package-lock.json](.kilo/package-lock.json)
- [package.json](.kilo/package.json) · dependencies

### backend

- [.env.example](backend/.env.example)
- [requirements.txt](backend/requirements.txt)

### backend/app

- [__init__.py](backend/app/__init__.py)
- [config.py](backend/app/config.py) · Settings
- [database.py](backend/app/database.py) · get_db
- [demo.py](backend/app/demo.py) · demo_user_id, get_or_create_demo_user
- [main.py](backend/app/main.py) · run_boot_retention, health
- [models.py](backend/app/models.py) · Base, new_uuid, User, ChatSession, Message, MemoryAtom, FactVersion, RetrievalLog, RetentionLog, UserSettings, SearchLog
- [provider.py](backend/app/provider.py) · get_llm, get_llm_name, get_vision_llm, get_vector_store, get_search_service
- [schemas.py](backend/app/schemas.py) · SessionCreate, SessionOut, MessageOut, ChatTurn, ChatRequest, ChatChunk, ChatDone, AtomIn, AtomUpdate, AtomCreated, AtomOut, FactVersionOut, RetrievalLogOut, RetentionLogOut, RetentionSweepRequest, RetentionSweepResult, DashboardSummary, UserSettingsOut, UserSettingsUpdate, SearchLogOut
- [vectorstore.py](backend/app/vectorstore.py) · VectorStore, NumpyVectorStore, ChromaVectorStore, build_vector_store

### backend/app/routers

- [__init__.py](backend/app/routers/__init__.py)
- [chat.py](backend/app/routers/chat.py) · chat
- [memory.py](backend/app/routers/memory.py) · summary, list_atoms, create_atom, update_atom, delete_atom, restore_atom, atom_versions, list_fact_versions, list_retrieval_logs, list_retention_logs, retention_sweep
- [sessions.py](backend/app/routers/sessions.py) · list_sessions, create_session, get_session, rename_session, delete_session, touch_session
- [settings.py](backend/app/routers/settings.py) · get_settings, update_settings

### backend/app/services

- [__init__.py](backend/app/services/__init__.py)
- [context.py](backend/app/services/context.py) · build_system_prompt, build_memory_context
- [extractor.py](backend/app/services/extractor.py) · parse_expiry, is_question, MemoryExtractor
- [llm.py](backend/app/services/llm.py) · LLMError, LLMService
- [ollama.py](backend/app/services/ollama.py) · OllamaLLM
- [retention.py](backend/app/services/retention.py) · RetentionManager, expire_due_atoms, auto_archive, archive_idle_sessions, reactivate_session_atoms
- [retrieval.py](backend/app/services/retrieval.py) · RetrievalEngine
- [temporal.py](backend/app/services/temporal.py) · TemporalManager
- [websearch.py](backend/app/services/websearch.py) · SearchResult, should_search, DuckDuckGoProvider, TavilyProvider, SearchService

### backend/scripts

- [gen_diagrams.py](backend/scripts/gen_diagrams.py) · fetch_knowledge_graph, parse_schema, build_html, main
- [gen_erd_from_sql.py](backend/scripts/gen_erd_from_sql.py) · parse_schema, build_html, main
- [gen_knowledge_graph.py](backend/scripts/gen_knowledge_graph.py) · Builder, slug, clip, build_demo, extract_locomo_sample, load_locomo_sample, balance_questions, session_key_from_evidence, build_locomo, write_datasets, main
- [gen_table_schema.py](backend/scripts/gen_table_schema.py) · parse_schema, card, main
- [ingest_docx.py](backend/scripts/ingest_docx.py) · parse_atom, read_bullets, post_atom, main
- [ingest_locomo.py](backend/scripts/ingest_locomo.py) · parse_datetime, fallback_atoms, extract_with_retry, main
- [load_seed.py](backend/scripts/load_seed.py) · backup, wipe, load_seed, reconcile_confirmation, rebuild_vector_store, report
- [make_profile_docx.py](backend/scripts/make_profile_docx.py) · build, main

### backend/tests

- [conftest.py](backend/tests/conftest.py) · snapshot_ids, delete_rows_not_in, db
- [test_chat_pipeline.py](backend/tests/test_chat_pipeline.py) · StubLLM, stubbed_app, cleanup_demo_data, test_chat_streams_and_stores_memory, test_retrieval_returns_stored_atoms, test_chat_versions_changed_fact
- [test_extractor.py](backend/tests/test_extractor.py) · test_normalize_atom_valid, test_normalize_atom_rejects_missing_fields, test_normalize_atom_rejects_bad_type, test_priority_defaults_to_distinct_confidence, test_llm_confidence_still_wins_over_priority_default
- [test_ollama_llm.py](backend/tests/test_ollama_llm.py) · test_embed_local, test_complete_json_local, test_stream_chat_local, test_ready_check_raises_clear_error
- [test_retention.py](backend/tests/test_retention.py) · test_rule_always_kept, test_critical_always_kept, test_old_event_archived, test_recent_atom_kept, test_sweep_archives_and_logs, test_idle_session_atoms_archived_and_current_session_excluded, test_reactivate_resumes_idle_archived_atoms, test_reactivate_ignores_expiry_archives, test_locomo_sessions_archive_after_two_days
- [test_temporal.py](backend/tests/test_temporal.py) · test_new_fact_inserted_as_active, test_same_value_reinforces_without_duplicate, test_reinforcement_bumps_confidence_and_confirms, test_low_confidence_atom_starts_unconfirmed, test_value_change_versions_fact, test_events_accumulate_same_subject_attribute
- [test_tier1_features.py](backend/tests/test_tier1_features.py) · StubLLM, StubSearchService, stubbed_app, cleanup_demo_data, test_should_search_informational, test_should_search_skips_personal, test_parse_expiry, test_chat_request_expires_at_stores_on_atoms, test_done_event_reports_expiry_from_text, test_expired_atoms_archived_and_pinned_exempt, test_sweep_archives_expired_and_logs, test_settings_roundtrip_and_prompt_injection, test_search_event_and_log, test_no_search_for_personal_query, test_pin_filter, test_done_event_reports_retrieved_memory

### data

- [locomo10.json](data/locomo10.json) · 10 entries
- [locomo_sample.json](data/locomo_sample.json) · dataset, sample_id, speaker_a, speaker_b, sessions, questions

### db

- [schema.sql](db/schema.sql)
- [seed.sql](db/seed.sql)
- [seed_data.json](db/seed_data.json) · _meta, user, chat_sessions, messages, memory_atoms, fact_versions, retention_logs, retrieval_logs, search_logs, user_settings

### docs

- [DATABASE_DESIGN.md](docs/DATABASE_DESIGN.md)
- [DBeaver_guide.md](docs/DBeaver_guide.md)
- [ERD.md](docs/ERD.md)
- [diagrams.html](docs/diagrams.html)
- [erd_from_sql.html](docs/erd_from_sql.html)
- [table_schema.html](docs/table_schema.html)
- [user_profile.docx](docs/user_profile.docx) · 45 paragraphs

### frontend

- [next.config.mjs](frontend/next.config.mjs)
- [package-lock.json](frontend/package-lock.json)
- [package.json](frontend/package.json) · name, version, private, scripts, dependencies

### frontend/app

- [globals.css](frontend/app/globals.css)
- [layout.js](frontend/app/layout.js)
- [page.js](frontend/app/page.js)

### frontend/app/dashboard

- [KnowledgeGraphView.jsx](frontend/app/dashboard/KnowledgeGraphView.jsx)
- [page.js](frontend/app/dashboard/page.js)

### frontend/app/lib

- [api.js](frontend/app/lib/api.js)

### frontend/public/knowledge-graph

- [index.html](frontend/public/knowledge-graph/index.html)

### frontend/public/knowledge-graph/css

- [style.css](frontend/public/knowledge-graph/css/style.css)

### frontend/public/knowledge-graph/data

- [graph.json](frontend/public/knowledge-graph/data/graph.json) · demo, locomo

### frontend/public/knowledge-graph/js

- [app.js](frontend/public/knowledge-graph/js/app.js)
- [data.js](frontend/public/knowledge-graph/js/data.js)
- [graph.js](frontend/public/knowledge-graph/js/graph.js)
- [search.js](frontend/public/knowledge-graph/js/search.js)

### knowledge-graph

- [index.html](knowledge-graph/index.html)

### knowledge-graph/css

- [style.css](knowledge-graph/css/style.css)

### knowledge-graph/data

- [graph.json](knowledge-graph/data/graph.json) · demo, locomo

### knowledge-graph/js

- [app.js](knowledge-graph/js/app.js)
- [data.js](knowledge-graph/js/data.js)
- [graph.js](knowledge-graph/js/graph.js)
- [search.js](knowledge-graph/js/search.js)
