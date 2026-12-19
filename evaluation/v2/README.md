# Running the correction evaluations

## Frozen four-context reader pilot

Run from the repository root on Windows. Confirm an installed local model and adequate free memory before selecting it. The following commands illustrate two distinct protocols. Substitute tags from the local inventory.

```powershell
python -m evaluation.v2.pilot --direct --model gemma4:12b
python -m evaluation.v2.pilot --reasoning --model deepseek-r1:8b
python -m evaluation.v2.status --direct
python -m evaluation.v2.compare --direct --commit (git rev-parse HEAD)
python -m evaluation.v2.compare --reasoning --commit (git rev-parse HEAD)
```

Omit both switches for the original provider-default 512-token protocol. Direct requests set think=false with 512 output tokens. Reasoning requests set think=true with 2,048 output tokens. Each protocol has its own results directory. The context window remains 4,096 tokens. Only compare readers under the same protocol. A complete file has six cases, four responses per case and a completion marker. A matched case has all four answers. Mention counts track expected values without stale values, and any stale mentions. They are diagnostics on frozen evidence.

Use one writer at a time. Repeat the identical pilot command after resolving an infrastructure failure. It copies the longest compatible prefix to a new file and generates the missing responses. It never selects by answer correctness. If the runner, commit, options, model inventory entry, fixture hash or provider version differs, it starts fresh. The Windows desktop_run module can process remaining candidates sequentially with the same switches. Check all candidate model sizes first.

## Live paired evaluation

This run rebuilds memory. Install the backend dependencies and use a dedicated local PostgreSQL database named `memory_eval_v2`. Set DATABASE_URL explicitly. Use local Ollama with llama3.2:3b and all-minilm installed. From the repository root run the following commands, substituting the actual private output filename.

```sh
LLM_PROVIDER=ollama OLLAMA_CHAT_MODEL=llama3.2:3b OLLAMA_EMBED_MODEL=all-minilm backend/.venv/bin/python evaluation/grounding/experiment_v2.py
backend/.venv/bin/python -m evaluation.v2.paired_report evaluation/v2/local-runs/paired-EXAMPLE.jsonl
```

The runner uses four fresh users per case, one transaction rolled back on close and independent in-memory indexes. Application database initialization may create or upgrade tables. Never use the application database. The evidence allowance is 768 UTF-8 bytes. Raw arms share selected turns. Structured arms share extraction outputs within an extractor version.

| Arm | Extractor | Temporal policy | Retrieval | Added context |
|---|---|---|---|---|
| S0 | None | None | None | None |
| S1 | Raw | None | Similarity | None |
| S2 | Raw | None | Same turns as S1 in time order | None |
| S3 | V1 | V1 | V1 | None |
| S4 | V2 | V1 | V1 | None |
| S5 | V1 | V2 | V1 | None |
| S6 | V2 | V2 | V2 | None |
| S7 | V2 | V2 | V2 | Supporting source quotations |
| S8 | V2 | V2 | V2 | Repeated values |
| S9 | V2 | V2 | V2 | Neutral punctuation matching S7 byte length |

S4 tests V2 extraction and preserved content using the common renderer. S5 retains V1 candidates, which can lack V2 operation metadata. S6 changes retrieval as well as combining both components. S7–S9 add material only when a supporting quote contains the full value, occurs in a turn and fits all three budgets. Byte matching does not guarantee equal token counts. Check whether actual prompts differ before attributing effects. The six fixtures are development diagnostics.

## 30- and 150-case development comparisons

Use one writer per name. Run from the repository root with local PostgreSQL and Ollama. The flag below selects the dedicated memory_eval_v2 database using the configured local PostgreSQL connection. The application database is never selected for the evaluation.

```powershell
python -m evaluation.v2.development --name paired01 --use-eval-db
python -m evaluation.v2.development --name paired01 --report
```

The first command processes both sets in order. Repeat it to resume the same run. Add --size 30 or --size 150 to select one set. Output stays in the ignored local-runs directory. Each case uses an isolated history and shares a seeded answer across byte-identical prompts within that case. Each extra session links to the preceding message for withdrawal handling, as in the original synthetic protocol. The scorer requires a whole expected phrase and excludes any supplied stale phrase. Missing and withdrawn answers use the fixture's Unknown target. The two sets are separate development benchmarks. Their totals should not be pooled.

Use --bounded with a fresh run name for both datasets to set the same seed (42), temperature (0), context window (4096) and token cap (512) on both extractors. This also sets a 120-second HTTP timeout for extraction. The application fallback remains active. Discarded truncated JSON counts as an extraction failure and a cutoff. The summary reports these events separately. The denominator still includes affected cases.

## Replay against private LongMemEval oracle checkpoints

Use a private Windows baseline directory under `evaluation/v2/local-runs` containing
the original `oracle.json`, `sample30.py`, `compare30.py`, manifest, extraction cache
and 30 case files. The runner verifies the release and runner hashes, ordered case
IDs, pinned baseline revisions, model digests and extraction settings. It does
not execute baseline scripts or change their files. Use a new name for a new
revision. Repeat the same command after an interrupted run.

```powershell
python -u -m evaluation.v2.longmem_replay --baseline external1219 --name timeline
python -m evaluation.v2.longmem_replay --baseline external1219 --name timeline --report
```

Only the new V2 runs fresh inference. V1, Old (591ae52) and New (7c22fbb) are
saved paired predictions. Plain uses the revised evidence without the timeline
reading instructions. Revised uses the application renderer. The comparison
holds the 768-byte ceiling, local models and seeded generation settings fixed.
It uses the original user-only, chronological replay with a separate synthetic
session for each message. The runner scores all cases offline with token F1,
token exact match and whole-phrase inclusion. It counts failed baseline arms
as zero and reports their number. Intervals use 10,000 paired bootstrap draws.
These are adapted oracle-session diagnostics. Reserve disjoint questions and
sessions for any transfer claim after inspecting failures.

### Full-history end-to-end replay

From the repository root on the evaluation desktop, run
`python -u -m evaluation.v2.end_to_end`. Repeating the command resumes the
same revision. Use one writer only. Run `python -m evaluation.v2.end_to_end --report`
to recompute final scores from the saved predictions.

The runner uses the pinned LongMemEval S release and the local model digests
in the earlier run manifests. It replays all user turns with up to six preceding
messages from the same session, then evaluates V1, V2 at a58495a and the
current V2 ranker and renderer. The two V2 arms share identical extractor code.
All arms use compact structured Ollama output. Each pass can return three
facts in 512 tokens. A cutoff or malformed response gets a single retry for
one fact in 1024 tokens. The supporting quote supplies the content field.
An exhausted retry ends the pass and preserves earlier validated facts.
Only complete responses are cached. Each revision gets a separate directory
under local-runs. Keep those directories private.

The progress file counts fully paired histories. Extraction calls include
retries and exclude cache hits. Cutoffs count length stops, recovered counts
valid retries (including empty lists), and discarded counts exhausted requests.
Arm timings include cache reuse, so they measure elapsed replay work and
cannot be used as independent cold-start latency benchmarks. Compare the
three versions within this protocol. Historical unrestricted generations
and the shared-index experiment are separate measurements.

For short, simple declarations, the evaluator skips a redundant follow-up
generation when each clause already has a matching quoted value. Compound
sentences, multiple quantities, responses at capacity, and retries retain
the original follow-up path. The model statistics count avoided passes.
