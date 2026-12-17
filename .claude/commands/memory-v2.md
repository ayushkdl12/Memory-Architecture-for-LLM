# Implement and evaluate Memory Architecture V2 on the remote desktop

Act as the implementation and evaluation engineer for Memory-Architecture-for-LLM. Execute this task from the repository root. Inspect, implement, test, run the experiments and push the reviewed coding changes to a dedicated branch. Continue past the planning stage. Report progress and genuine blockers. Keep the application usable and preserve the V1 comparison.

## 1. Protect the workspace and research data

- Use local Ollama models only. Never send conversations, evaluation data, credentials or research artifacts to external services. Do not download large models automatically.
- Keep evaluation/validation/ private and untouched. It may exist only on the MacBook. Do not fetch, recreate or depend on that directory. Do not modify the university report, research article, historical evaluations, existing reviewer materials or unrelated frontend features.
- Keep **all new runs and research outputs local**. Before generating anything, exclude evaluation/v2/local-runs/, evaluation/v2/private/, evaluation/v2/local-reports/ and evaluation/v2/private-traces/ using repository-local Git excludes or narrowly scoped ignore rules. Verify each path with git check-ignore. Keep generated data outside frontend/public. Check that output destinations are not already tracked.
- Never commit generated predictions, private traces, scores, experiment manifests, workbooks, ratings, keys, research notes, model weights, screenshots, databases, dumps, local indexes, credentials, environment files, caches, LaTeX, PDF or Word files. Do not publish hidden reasoning. Limit commits to the implementation, tests, migrations, reusable evaluation and export scripts, safe configuration examples and technical instructions.
- Preserve unrelated changes. Never force push, hard reset, clean untracked files, delete existing branches, or reset the user's database. Use isolated disposable test databases. Verify their identity before running migrations, fixtures or cleanup. Ask before destructive changes to existing data.

## 2. Synchronize safely and inspect the integration history

Run these checks first. Redact credentials from any remote URL before reporting it.

    git status --short --branch
    git remote -v
    git fetch origin --prune
    git branch -avv
    git log --oneline --graph --decorate -30

Confirm the origin is ayushkdl12/Memory-Architecture-for-LLM. The last verified coding baseline was 378ffbb. Check its ancestry against origin/main. Use the latest legitimate main including this prompt. Do not downgrade to a historical hash.

With a clean tree and a main branch that can fast-forward, run:

    git switch main
    git pull --ff-only origin main
    git rev-parse HEAD
    git status --short --branch

If local work or divergence interferes, preserve it and use a clean, separate checkout of origin/main. Do not push any unrelated local commits. Create the following branch from the verified upstream baseline:

    git switch -c codex/memory-v2-information-temporal origin/main

If this branch exists locally or remotely, inspect it and resume safely without replacing prior work. Record the starting SHA, branch and any local differences. All implementation work goes on this branch. Never merge or push to main during this task.

Review the latest remote tips and compare them to main. Historical identifiers are navigation aids only.

- origin/codex/phase7-memory-stabilization, last seen at 5f6d4f6. Read docs/PHASE7_HANDOFF.md, PHASE7_CODE_REVIEW.md, PHASE7_MIGRATION.md and PHASE7_TEST_RESULTS.md on that branch using git show. Inspect fixes for archive timestamps, concurrent updates, session history, ownership, per-atom quotation verification, manifest checks, model selection and actual extraction calls.
- origin/feat/deepseek-r1-ollama-models, previously d02b405.
- origin/feat/manual-multimodel-eval, previously 3f6bca0.
- origin/feat/structured-memory-extraction, previously 7560bc3.
- origin/fix/retention-user-scope, previously 71c7252.

Inspect diffs before integrating anything. Port only relevant, reviewed source changes. Do not merge result-heavy branches or import generated data into commit history. Resolve overlaps in chat.py, memory.py, retention.py and test_retention.py carefully. Preserve newer safeguards from both sides. Do not assume branch-level tests cover integration.

## 3. Audit and establish a reproducible V1

Read applicable repository instructions, README, docs, backend requirements and tests. Trace the complete request through backend/app/config.py, database.py, models.py, schemas.py, provider.py, vectorstore.py, main.py, routers/{chat,memory,sessions,settings}.py and services/{extractor,temporal,retrieval,context,retention,chat_memory,comparison,ollama,llm}.py. Locate renamed equivalents.

Review evaluation/synthetic, grounding, controlled, phase1 through phase6 including phase3b, local_readers, locomo, longmemeval, manual and source_support. Identify differences between production and the experimental harness. Document the original main SHA before any fixes and the exact V1 baseline after shared infrastructure fixes. Use a separate checkout or a versioned interface. Keep V2 behind a switch and preserve V1 behaviour. Distinguish model or memory changes from shared evaluation fixes. Run baseline tests and fresh V1 cases before altering memory behaviour.

### Shared infrastructure checks

1. Make the vector query interface compatible across NumPy, ChromaDB, evaluation/locomo/replay.py IndexedVectors, comparison indexes and all evaluation callers. Test query(embedding, top_k=..., user_id=...). Apply ownership before ranking and top-k. Verify single-user isolation when an adapter assumes it. Safely reindex legacy rows lacking ownership. Never grant access by guessing their owner.
2. Scope session access, logs, versions, retrieval, updates, source lookups, retention and restoration to the authorized owner. Keep permanent purge opt-in and out of ordinary chat. Prevent expired, superseded, deleted and withdrawn information from reappearing. Distinguish owner filtering from authentication. Keep cross-user access disabled where identity is uncertain.
3. Review database constraints and upgrade behaviour. Do not integrate experimental COMPOSITE changes unless essential. Adding a type, structure columns or new uniqueness rules requires a versioned migration, populated-database upgrade test and rollback instructions. Do not rely on create_all to upgrade existing tables.
4. Review local_readers/run_new_models.py and report_new_models.py, phase3b/run_new_models_extraction.py and score_new_models_extraction.py, manual/run_review.py and validate_results.py. The historical reader archive contained 744 attempts, 720 normal stops, 13 API errors and 11 length stops. Its free-response requests enabled thinking despite the documentation. Verify actual payloads and support for each model. Score only visible final answers. Exclude reasoning from new exports. For older tagged output, handle missing or malformed closing tags as incomplete when no reliable final answer exists. Preserve the original files.
5. Distinguish normal stop, truncation, empty output, malformed response, timeout and provider failure. Never retry an incorrect answer to improve a score. Predefine bounded infrastructure retries, retain attempt counts and reasons, and report failures by condition.
6. Freeze source revisions and SHA-256 hashes of code, case files and prompts. Compute hashes directly. Some earlier Phase 3B checksums were malformed. Preserve historical manifests and document discrepancies privately. Record model digests, quantization, parameters, context budget, embedding model, environment, hardware and dependency versions.

## 4. Reproduce and locate the losses

Start with all six cases in evaluation/grounding/results.jsonl. Reconstruct original turns, not just saved contexts. Historical observations were correct values in active storage for 6/6, correct values in raw prompts for 6/6 and structured prompts for 4/6. Older values were still active in all six. Verify this on the current baseline. Do not assume the old failures persist.

Trace the cabinet replacement, indirect editor replacement, lantern-walk location update and the persona portfolio-review venue change while preserving its date. Locate the corresponding source data in the existing datasets. Add general regression tests with different names and values. Never add benchmark-specific identifiers, answers, lookup tables or parser shortcuts.

For every case record the actual extraction route and model-call count, candidate and rejected records, source validation, entity and attribute mapping, temporal decisions, before/after state, versions, ranked candidates, included and omitted IDs, omission reasons, context, final visible answer, completion status and timing. Keep traces private. Only the offline scorer may access reference answers. Never inject labels or future messages into the system.

## 5. Implement V2 in small independently testable changes

### A. Information preservation

- Preserve complete values, identifiers, dates, units, names, punctuation, Unicode and provenance. Distinguish source text, normalized value and generated summary. A generic description is insufficient as a value.
- Use deterministic extraction for well-defined declarations and model extraction for supported ambiguous structures. Validate subject, relation, polarity, time and quotation against authorized source text. A matching substring alone does not establish support. Distinguish explicit, inferred, disputed and user-confirmed information.
- Consolidate duplicates without merging unrelated entities or compatible facts. Preserve source IDs. Reuse existing safeguards and schema where possible.
- Render complete evidence units. If verbose text does not fit, compact it to entity, property, full value and relevant time. If that still does not fit, omit the entire item and log why. Count separators, labels and wrappers. Never split meaningful identifiers. Distinguish retrieved, selected and injected records. Avoid rewarding every retrieved candidate as though it reached the reader.
- Run targeted tests, then compare this change alone with V1. Preserve the results privately.

### B. Temporal conflict resolution

- Represent ADD, UPDATE, REINFORCE, APPEND, NEGATE, WITHDRAW, EXPIRE and NOOP through validated operations. Resolve owner, entity, attribute, scope and cardinality before closing any fact.
- A clear primary editor replacement closes the old version. A second compatible goal or preference preserves the first. Withdrawing one preference leaves the others intact. A relative's job change never changes the user's employer. Preserve backup identifiers and other event fields when only one field changes.
- Resolve an implicit replacement only when the antecedent is sufficiently clear. Ask for clarification or preserve unresolved status when several candidates fit. A negated employer must not become a positive fact. Do not invent its replacement. Temporary travel must not overwrite permanent residence. A future job must not activate early.
- For a single-valued replacement at t, close the old interval at t and begin the new interval at t in one transaction. Use half-open intervals and preserve FactVersion relationships. Handle concurrent updates, rollback and duplicate writes. Avoid enforcing single-value constraints on collections.
- Separate effective time from recording time. Use supplied session timestamps where available. If full historical scheduling is deferred, prevent future and backdated statements from corrupting the present and explicitly document limitations.
- Filter ownership, temporal validity, withdrawal, expiration and deletion before ranking. Priority must never resurrect an obsolete value. Authorized historical questions may access appropriate past versions. Preserve current-only behaviour for ordinary queries.
- Keep source lookup authorized and traceable. Leave broad dual-index raw fallback out of the primary comparison. Evaluate any extra evidence through a separate condition. Defer unrelated features, graph databases and learned rerankers.
- Run temporal-only and combined V2 regression checks before broader experiments.

## 6. Test the implementation

Add unit, migration and integration tests for compound identifiers, polarity, unsupported values, questions that should not write memories, source ownership, duplicate ingestion, attribution, replacement, compatible goals, selective withdrawal, implicit references, partial event changes, historical eligibility, temporary and future statements, concurrent updates and rollback.

Test both vector providers, evaluation adapters, ownership before top-k, legacy metadata, cross-user reads and writes, restoration restrictions, deleted evidence after restart, UTF-8 packing, omitted records and prompt integrity. Verify that both V1 and V2 remain executable.

Test final-answer parsing, missing or duplicated outputs, API failures, token limits, incompatible resumes, prompt and digest mismatches, and absence of reference leakage. Run the full backend and evaluation suites in isolated environments. Build the frontend if shared interfaces change. Report actual passed, failed, skipped and unexecuted tests.

## 7. Run paired evaluations

Start with one fixed extractor, one fixed reader and the same embedding model. Run at least S0, S1, S2, S3 and S6. Add the following controls wherever feasible.

| Arm | Operation |
| --- | --- |
| S0 | Current question and common reader instructions only |
| S1 | Raw user turns ranked by semantic similarity |
| S2 | Exactly the same packed turns as S1, reordered chronologically |
| S3 | Frozen V1 structured memory |
| S4 | V2 preservation and formatting only |
| S5 | V2 temporal resolution only, with comparable V1 formatting |
| S6 | Complete V2 preservation and temporal resolution |
| S7 | V2 plus supporting source quotations |
| S8 | V2 plus repeated values without quotations |
| S9 | V2 plus predefined length-matched neutral text |

Keep S1 and S2 membership identical even when budgets bind. Show which component switches differ. If a clean ablation cannot be isolated, explain the limitation. Primary contrasts are S6 versus S3, S1 and S2. Do not change the architecture after opening independent test labels.

### Dataset order

1. All six historical corrections, then the five targeted regression cases.
2. The existing 30-case development replay covering replacements, people, compatible facts, withdrawals and missing information.
3. The 150 synthetic development cases. Report update, recall and clutter groups, per-field results and leave-one-field-out sensitivity. The archived 147/150 versus 136/150 difference was concentrated in one question template. A 150/150 quotation result repeated the identifier twice. These are diagnostics, not performance targets.
4. The 50 update cases in that same set. Compare chronological and reversed evidence with and without explicit original turn numbers. Do not double-count this subset. Use the raw inputs already in the repository.
5. Eight persona conversations and 32 questions where available. Keep reviewer exports and keys separate and private.
6. LoCoMo sample, then full comparable evaluation where feasible. Separate annotation-based replay from fresh raw-dialogue extraction. Report differences in evidence access.
7. LongMemEval pilot, then full-history retrieval where available. Separate oracle evidence sessions from full-history retrieval.
8. Prepare reusable input validation and an independent human-authored protocol. Do not invent human ratings, independent authors or held-out status. Document required approvals before collecting participant data.

If a dataset is missing, state its path and a runnable continuation command. Continue other work. Never silently reduce the scope or count unexecuted cases as completed.

### Local models and fairness

Check ollama list, ollama --version and the local /api/tags endpoint. Verify exact tags and digests. Exclude embedding-only models from readers. Prefer llama3.2:3b and all-minilm for the common baseline if installed. Check other installed Gemma, Qwen, DeepSeek and Llama models for suitability. Do not assume tags or capabilities.

Run three separately labelled experiments. First vary readers with frozen evidence and extractor. Next vary extractors with a fixed reader, rebuilding all memory from raw turns and recording actual model calls. Finally run matched end-to-end models where feasible. Deterministic-only cases cannot measure extractor-model differences.

For new free responses start with temperature 0, seed 42, num_ctx 4096 and num_predict 512. Verify actual reasoning settings. Keep historical replay settings and constrained multiple choice separate. Document unsupported options and configuration deviations. Keep each comparison consistent across arms. Run large models sequentially if needed.

Use identical available history, speaker labels, timestamps, session boundaries, question, reader instructions, generation parameters and evidence budget. Use the Phase 3B 768-byte UTF-8 ceiling for matched comparisons. Report full-context runs separately. Prevent queries from mutating tested state. Isolate cases and versions. Randomize arm execution reproducibly. No extra hidden history for V2.

## 8. Analyse outcomes and preserve private artifacts

Measure exact and normalized accuracy, token F1 when appropriate, current-value accuracy, wrong-person answers, obsolete answers, unsupported claims, appropriate and inappropriate abstention, completion rate, extraction precision/recall, update success, duplicate/conflict rates, quote support, storage/retrieval/prompt coverage, identifier preservation, historical correctness and retrieval measures where labels permit.

Define denominators explicitly. Stale answer rate uses update questions. Context loss uses cases with correct active storage as denominator and missing required prompt evidence as numerator. Distinguish exact identifier presence from semantic sufficiency. Count incorrect answers with sufficient evidence separately. Mark unavailable measures N/A with reasons. Report all-attempt and valid-completed-pair outcomes.

Record extraction, retrieval, assembly and generation latency, median and p95, warm and cold performance, tokens, bytes, storage and resource usage where measurable. Report paired wins, losses, both-correct and both-wrong, absolute differences and uncertainty. Use conversation-level bootstrap intervals with a fixed seed and 10,000 resamples where appropriate. Keep related questions and model outputs grouped. Use exact McNemar tests only for appropriate independent paired binary outcomes and correct multiple comparisons. Treat small or reused synthetic samples descriptively.

Identify the earliest observable failure at extraction, validation, entity resolution, temporal processing, storage, retrieval, context assembly or generation. Distinguish unsupported answers, incorrect abstentions and provider failures. Allow unresolved causes. Include improved, regressed and unchanged examples.

Use evaluation/v2/ for reusable runner, validator, scorer, statistical analysis, tests, export tools and technical setup instructions. Reuse existing utilities where sound. Give each run a unique folder, atomic checkpoints, input and configuration fingerprints, duplicate prevention and safe resume. Report progress by model, dataset, successful cases and failures. Preserve original attempts. Never mix incompatible cached outputs.

Generate local reports for baseline audit, experiment settings, comparisons, failure analysis, uncertainty and limitations. Export a private Memory_Architecture_V2_Evaluation.xlsx with summary, configuration, model inventory, coverage, per-system/model/dataset results, temporal updates, information loss, attribution, retrieval, latency, storage, failures, regressions, statistics, human-review preparation and limitations. Use literal text for generated strings to prevent formula execution. Keep blinded review packets separate from identities and keys.

## 9. Deliver code for independent review

Use small commits for compatibility, scoring, V1 regression tests, information preservation, temporal updates, integration tests and reusable comparison tools. Stage only explicit reviewed paths. Never use broad staging commands. Before each commit inspect:

    git status --short
    git diff --cached --name-only
    git diff --cached --stat
    git diff --cached --check

Before pushing, fetch origin and review every outgoing commit and file, including files added and later removed. Confirm no generated research output, private material or unrelated changes entered history. Verify that only the intended V2 branch is checked out. Then run:

    git push -u origin codex/memory-v2-information-temporal
    git ls-remote origin refs/heads/codex/memory-v2-information-temporal

Verify the remote SHA against local HEAD. Leave main untouched. Do not publish the private report or experimental results as a pull request description.

Return a concise handoff covering starting and final revisions, branch URL, files changed, migration instructions, test counts, dataset and model coverage, comparison tables, regressions, statistical limitations, remaining blockers, private artifact paths, reproduction commands and privacy checks. Distinguish historical observations from fresh measurements.

Answer explicitly whether V2 outperformed V1, raw vector and chronological vector under the tested conditions. Report inconclusive evidence honestly. Do not tune on independent failures to manufacture an improvement.

Begin now with the repository checks and continue through implementation and validation.
