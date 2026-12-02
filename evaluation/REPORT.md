# Memory agent evaluation

## Synthetic cross-session recall

A 15-case pilot preceded a held-out set of 150 scenarios generated from five templates with different names and numeric identifiers. Each question was asked without conversation history. Real Ollama extraction fed the temporal manager, retrieval engine and prompt builder. All three answering conditions used Llama 3.2 3B locally. Answers had to contain the full current value and omit the superseded value. This automatic test measures exact fact recall on short templated dialogues.

### Correct answers on synthetic scenarios

| Group | Cases | Stateless | Raw vector | Memory |
|---|---|---|---|---|
| Update | 50 | 0 | 39 | 29 |
| Recall | 50 | 0 | 48 | 45 |
| Clutter | 50 | 0 | 49 | 46 |
| All | 150 | 0 | 136 | 120 |

The raw vector condition answered 24 cases correctly where the memory agent failed. The reverse occurred in 8 cases (two-sided exact McNemar p = 0.0070). Repeated templates limit generalization beyond this set. The agent met the overall 75% recall target but missed the 80% target for changed facts. It received the expected string in 139 of 150 prompts. A correct stored value alone did not guarantee that the final answer used it.

Case 0 illustrates a successful employer update from Fern 521 to Dune 590. The memory agent answered Dune 590. In case 6, the project name changed from Kestrel 926 to Pine 909. The new value reached the prompt, but the agent answered Kestrel 926. The logged data establish the failure after context inclusion. They do not identify which prompt feature caused it.

In a separate paired ablation, each of the 50 update scenarios was extracted once for both conditions. Keeping the shortlist fixed and filtering closed records changed 36 prompts. The model answered 3/50 correctly with historical versions eligible and 27/50 with the active filter. Extraction was rerun for this experiment, so its totals can differ from the main comparison.

## LoCoMo-MC10

Official ten-choice questions were matched by ID within each completed conversation. The raw baseline embedded dated dialogue turns. The atom replay built a separate PostgreSQL transaction per conversation using the importer’s deterministic mode, which uses the dataset’s gold observations and event summaries. No answer choices or QA labels entered ingestion. The model selected an answer using the actual temporal, ranking and prompt-building services. This replay measures the supplied-observation import path. It does not score raw-dialogue LLM extraction.

The first condition scored active atoms immediately after ingestion. The second applied score-based and idle retention with a clock three days after the run. The importer supplied historical session activity dates and fresh atom validity timestamps. Access counts and retrieval logs from test questions were rolled back before retention. This experiment assesses a specific idle-state policy and does not reconstruct a historical deployment.

### LoCoMo answer accuracy

| Question type | Questions | Raw turns | Before | After |
|---|---|---|---|---|
| Overall | 1986 | 40.2% | 44.7% | 42.9% |
| adversarial | 446 | 15.2% | 54.0% | 55.2% |
| multi hop | 321 | 28.3% | 14.6% | 14.0% |
| open domain | 841 | 57.0% | 53.4% | 49.5% |
| single hop | 282 | 45.4% | 44.3% | 42.9% |
| temporal reasoning | 96 | 33.3% | 26.0% | 25.0% |

The paired conversations contained 3201 eligible atoms before the retention pass and 2533 afterwards. On identical questions, 45 answers changed from incorrect to correct and 80 changed from correct to incorrect. In conversation 26, 182 of 207 active atoms remained eligible after the new policy.

### Evidence retrieval in eight candidates

| Condition | Recall | Hit rate | MRR |
|---|---|---|---|
| Raw turns | 0.407 | 0.459 | 0.259 |
| Before | 0.511 | 0.574 | 0.235 |
| After | 0.527 | 0.588 | 0.207 |

Atom evidence is mapped through the dataset’s annotated observation text. Event summaries without annotated turn IDs cannot receive evidence credit. Retrieval metrics are macro averages over questions with resolvable gold evidence and are truncated at eight. The atom and raw-turn indexes contain different units. The original stored snapshot of conversation 26 had only one eligible atom and answered 49/199 correctly. Its original ingestion mode was unverified.

[LoCoMo-MC10 question file, revision 7d59a04](https://huggingface.co/datasets/Percena/locomo-mc10/tree/7d59a04/transformed)

## Latency and storage

### Warm retrieval on the local machine

| Atoms | Median ms | p95 ms | SQL MiB | Index MiB |
|---|---|---|---|---|
| 100 | 59.3 | 70.5 | 0.23 | 0.96 |
| 1000 | 58.2 | 72.8 | 0.69 | 9.62 |
| 5000 | 60.2 | 74.1 | 2.33 | 48.12 |

Each store size used five warm-up queries and twenty timed queries. Timings include query embedding, NumPy search, SQL filtering, logging and prompt assembly. Index construction and answer generation were excluded. Corpus vectors were synthetic 384-dimensional clusters around five real query embeddings. The PostgreSQL measurement covers the atom table and its indexes. The local machine also ran other evaluation workloads. Warm retrieval stayed below the two-second target. Median extraction across 300 synthetic turns was 14.9 seconds (nearest-rank p95 38.1 seconds), exceeding the three-second target.

## Document study

### Held-out document question answering

| Dataset | Questions | Exact matches | Token F1 |
|---|---|---|---|
| QASPER | 12 | 2 | 0.248 |
| HOTPOT | 12 | 2 | 0.238 |

The development slice used rows 0 through 11. The held-out slice used rows 12 through 23 of QASPER test and HotpotQA distractor validation. Each QASPER paper contributed its first question. Each HotpotQA upload combined the provided candidate articles into one document. Responses were scored against references using normalized exact match and token overlap. These small slices are diagnostic and are not full-dataset leaderboard evaluations.

The final held-out run abstained on 8/12 QASPER questions and 7/12 HotpotQA questions. An abstention represents insufficient selected evidence or rejection by the verifier and can occur even when the full document contains an answer. The browser workflow supports document upload, cited answers, extractive notes, three quiz formats, and saving source excerpts as personal memories. A separate authored document exercised all six API cases. It correctly answered the container count and abstained on a missing phone number. One short-answer key named the correct color but also claimed the answer was absent, contradicting its own citation. This illustrates a remaining quiz-quality error. Source IDs bind citations to real sentences. Whether a cited sentence actually supports the model’s claim requires semantic judgment. Two independent human ratings of quiz quality and cross-session consistency remain outstanding.

[QASPER](https://huggingface.co/datasets/allenai/qasper) · [HotpotQA](https://huggingface.co/datasets/hotpotqa/hotpot_qa) · [Reproduction instructions](README.md)
