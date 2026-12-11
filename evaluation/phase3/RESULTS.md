# Phase 3 development replay, December 11, 2026

The post-attribution baseline finished all 30 conversations. The final full replay recovered all 11 structured misses and all 10 quoted misses with no answer regressions. Both structured arms answered the 18 known-value questions correctly and abstained on the 12 remaining questions. The no-memory arm earned all its points from abstention.

| Saved run | No memory | Raw vector | Structured | With quotes |
|---|---:|---:|---:|---:|
| Original pilot, untouched_pilot_results.jsonl | 12 | 23 | 17 | 16 |
| Baseline, case6_fix_results.jsonl | 12 | 23 | 19 | 20 |
| Withdrawal and lookup changes, withdrawal_results.jsonl | 12 | 23 | 29 | 30 |
| Formatting replay on frozen atoms, direct_results.jsonl | 12 | 23 | 30 | 30 |
| Fresh end-to-end replay, final_results.jsonl | 12 | 23 | 30 | 30 |

| Group, six cases each | Vector | Structured before → after | With quotes before → after |
|---|---:|---:|---:|
| Replacement | 4 | 5 → 6 | 5 → 6 |
| Two people | 5 | 4 → 6 | 3 → 6 |
| Compatible information | 5 | 4 → 6 | 6 → 6 |
| Withdrawal | 3 | 0 → 6 | 0 → 6 |
| Missing information | 6 | 6 → 6 | 6 → 6 |

## What changed

- Case 4 and cases 8–9 recovered after grounding complete named values and narrowing direct personal lookups to an exact user attribute. Case 7 also recovered in the quoted arm. The baseline lacks complete traces, so individual causes cannot always be isolated.
- In the intermediate replay, case 3 contained Pine 854 in the prompt but the reader abstained. The formatting replay regenerated 11 changed structured prompts from the same active facts and reused all other outputs. A direct field label recovered case 3 with no losses. The fresh replay independently ran all four arms on each of the same 30 inputs.
- Cases 13 and 16 now return the primary value. All six final compatible cases retain full backup identifiers. The earlier run sometimes stored a pronoun or a partial identifier even when it answered correctly.
- Cases 18–23 each left one inactive historical row and empty structured contexts. A standalone withdrawal closes the single personal fact, preference or goal from the preceding linked turn. The live chat uses prior user turns within the same chat. Synthetic replay links consecutive turns within each case across its synthetic sessions. Unrelated chats, ambiguous multi-atom sources, events and other people's records are excluded.
- The separate five-case replay in final_five.json scored 0/5, 5/5, 5/5 and 5/5 respectively. Grove 676 was present and Maple 769 absent from the updated editor context.
- The full replay stored a placeholder from a nondisclosure in cases 27–29. After filtering standalone nondisclosures, all six missing-information cases were rerun in nondisclosure_results.jsonl. All four arms scored 6/6 with no placeholder atoms. The unrelated teamwork preference was extracted in only two of six repeats, illustrating residual variability. The complete backend suite passed 64 tests including both NumPy and Chroma.

## Interpretation

These are development fixtures inspected during debugging. The five question templates and repeated withdrawal wording favor explicit parsing. Simple declarations use deterministic extraction. More complex wording can still invoke Ollama. Reader generation used llama3.2:3b (a80c4f17acd5), temperature 0, seed 42 and a 30-token cap. Embeddings used all-minilm (1b226e2802db). The existing scorer checks normalized containment and excludes a supplied stale value. The two final structured arms also matched all references when ignoring case, surrounding spaces and periods.

The quoted arm can repeat the original sentence and uses its own formatting. The pilot cannot isolate the benefit of quotation or establish general superiority. The withdrawal category tests one referential pattern. It says little about implicit negation, unrelated sessions, or ambiguous changes. The next independent evaluation needs unseen paraphrases, distractions, separate authorship and blinded judgment.

## Reproduction

Run from the project root with the backend environment, local Ollama models and an empty, dedicated PostgreSQL database. The offline check requires only Python.

~~~sh
python3 evaluation/phase3/compare_runs.py
createdb memory_phase3_repeat
export DATABASE_URL=postgresql+psycopg2:///memory_phase3_repeat
export LLM_PROVIDER=ollama
export PHASE3_OUTPUT=evaluation/phase3/repeat.jsonl
backend/.venv/bin/python evaluation/phase3/untouched_study.py
python3 evaluation/phase3/compare_runs.py --after "$PHASE3_OUTPUT"
~~~

Choose a fresh output path for each distinct run. Reuse a path only to resume the same configuration. The historical artifacts are preserved. Extraction for unconstrained messages may vary across runs.
