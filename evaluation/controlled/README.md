# Controlled free-response comparison

Eight newly authored two-session scripts are frozen in `cases.json`. All ten prior LoCoMo conversations had already been evaluated. This experiment uses separate, short scripted conversations and does not estimate long-dialogue LoCoMo performance. Each conversation uses its own rollback-only database transaction. Both retrieval systems ingest the same two user turns. The answer model sees only the test request and the context assembled by its assigned system. Each question is independent.

The run records every reply, injected context, model-reported prompt token count, elapsed request time, ingestion time, case fingerprint and local model digests in `responses.jsonl`. A shared ceiling of 768 UTF-8 bytes limits memory text. Both arms therefore have the same conservative upper bound on memory tokens, though actual token counts differ. The answer model has a 2,048-token window and a 96-token generation cap. The vector arm embeds each raw turn; the architecture embeds extracted active atoms. Both use normalized cosine search over an in-memory index. Timings include local model loading or swapping when it occurs. No retention aging is simulated.

Each conversation contributes one current-fact, one unchanged-fact and one missing-fact question. Fact scores check for the normalized expected value. Repeating the superseded value fails the current-fact check. Missing-fact scoring checks for the exact instructed abstention after normalization. This also measures instruction adherence: a paraphrase can abstain semantically and still fail. Two additional requests elicit conversational replies for human review. Exact scores do not measure tone or proactivity.

## Reproduce

Run from the repository root using local Ollama with `llama3.2:3b` and `all-minilm`. Use a dedicated empty PostgreSQL database with `memory_eval_followup` in its name. The runner resumes completed conversations only when fingerprints match. Use a separate working copy for an independent replication.

```sh
createdb memory_eval_followup_replica
DATABASE_URL=postgresql+psycopg2:///memory_eval_followup_replica LLM_PROVIDER=ollama backend/.venv/bin/python evaluation/controlled/run.py
python3 evaluation/controlled/report.py
```

The report validates complete matched results, exports the app summary and prepares a different anonymous row order for each human reviewer. The human study uses 72 replies per reviewer: one corrected-fact request, one helpful-use writing request and one unrelated writing request per system and conversation. Each reviewer works from only their assigned sheet and the [rubric](REVIEW.md). Completed ratings can be imported using the command in the rubric.
