# LongMemEval evidence-session pilot

The published oracle release has 500 questions. This pilot takes the first item in file order for each question type, treating IDs ending in `_abs` as a separate abstention group. Its seven questions have equal weight. Evidence-only histories make retrieval easier than the LongMemEval S and M settings. Use the pilot for trace inspection and integration testing.

The runner checks the input SHA-256, pairs turns into dated user/assistant exchanges, sorts sessions by the provided timestamp and sends identical exchanges to both memory systems. No-memory gets only the dated question. Vector memory embeds the original exchanges. The architecture runs the live extractor on each exchange, applies temporal updates, ranks active atoms and assembles memory context. The recorded source of an atom is its stored source message, including the associated session ID. Reinforcement need not change that origin. Both retrieval arms have eight candidate slots and a 768-byte memory allowance. An item appearing in the ranking can be outside the actual context window; the exact context is saved separately.

Each question runs inside an isolated database transaction. Completed questions are published atomically. Restarting with matching runner and dataset fingerprints resumes from those records. Decoding uses llama3.2:3b, temperature 0, seed 42, a 2,048-token context window and a 96-token output cap. The reported generation time excludes ingestion and retrieval. These are local lexical scores, with no external judge. Exact match compares case-folded word tokens. Token F1 measures multiset overlap with the reference. Session recall counts unique reference sessions represented among the eight candidates and excludes empty reference sets. Reference texts for abstention and preference questions can describe expected behavior, so a correct free-form answer may have a low lexical score.

From the repository root, use the project’s dedicated, empty evaluation database and local Ollama installation:

```sh
curl -fL https://huggingface.co/datasets/xiaowu0162/longmemeval-cleaned/resolve/main/longmemeval_oracle.json -o /private/tmp/longmemeval_oracle.json
DATABASE_URL=postgresql+psycopg2:///memory_eval_followup_20261201 LLM_PROVIDER=ollama backend/.venv/bin/python evaluation/longmemeval/pilot.py /private/tmp/longmemeval_oracle.json
```

The app reads `frontend/public/longmemeval-pilot.json` at `/evaluation/longmemeval`. Each question includes reference, generated replies, active inventory, retrieval order, source session IDs and exact injected context. The algorithms and release details are documented in the [official repository](https://github.com/xiaowu0162/LongMemEval).
