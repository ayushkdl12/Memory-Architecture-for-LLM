# Corrected-value pilot

The six newly authored scripts in cases.json were fixed before generation. Each has two user turns in separate sessions, followed by one question. Each assistant receives the same question and answer instructions. Only the context varies. The raw and hybrid conditions use dated-by-order source excerpts. The hybrid reserves up to half its byte allowance for structured atoms, then adds ranked raw excerpts followed by available source quotes until the shared 768-byte limit. The model runs locally with temperature 0, seed 42 and a 48-token response cap. Generation order is shuffled per case. The live extractor uses the application's ordinary generation settings, so replication may produce different memories.

The results retain proposed atoms that passed source validation, active values, ranked values, raw candidates, injected text, received answers, retrieval-plus-generation time to first token, total query time and separate ingestion times. Correctness requires the current value and excludes replies that mention the obsolete value. This conservative rule can penalize a valid historical explanation. There are no human ratings in this pilot. Six short sessions pairs provide diagnostic examples and wide uncertainty.

Run from the repository root with an empty disposable PostgreSQL database. To reproduce independently, use a clean copy without results.jsonl. The existing results and earlier experiments describe the code used at the time of their run. The original LoCoMo architecture replay used supplied annotations. Use the original commit for historical reproduction.

```sh
DATABASE_URL=postgresql+psycopg2:///memory_eval_followup_20261201 LLM_PROVIDER=ollama backend/.venv/bin/python evaluation/grounding/experiment.py
```

The live comparison is available in the chat memory dropdown under **Compare responses on the same chat**. It replays the latest six user turns of the selected chat and rolls back temporary atoms and access logs. It uses the configured live model and its normal decoding settings. The pilot uses independent two-session scripts and fixed answer decoding. Live generation timings exclude replay and retrieval; the pilot adds timed retrieval to both first-token and total answer time.

### Compare OpenAI answer models

With OPENAI_API_KEY set in your shell, list the model IDs visible to the API project, then supply one or more text-generation IDs compatible with the Responses API. A run sends six synthetic questions in three memory conditions per model and incurs API usage.

```sh
python3 evaluation/grounding/openai_readers.py --list-models
python3 evaluation/grounding/openai_readers.py --model MODEL_ID_A --model MODEL_ID_B --output readers.jsonl
```

This replay freezes the original extractor, embeddings, and retrieved contexts. Each output row records the requested and returned model ID, context, answer, token usage, current-value correctness and stale-value mention. Report correct rows out of six per model and condition. A complete run has 18 rows per distinct model. Failures leave a partial file for inspection. Use a fresh output path for another run.
