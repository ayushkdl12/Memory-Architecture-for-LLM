# Phase 2 synthetic benchmark audit

The archived test split has 150 independent scripted cases with 50 per group. Running audit.py re-scores the saved replies, verifies unique IDs and matching groups, checks source evidence, and writes paired_answers.csv. Each numbered gold turn is local to its case (one-based). It labels the supporting user statement, not a generated atom ID. Extraction can legitimately split or combine records.

## Label and coverage review

An assistant reviewed cases 0–14 against the wording of the questions. This selection covers each of the five subject templates in all three conditions. The 15 current values matched their supporting turns, all five obsolete labels matched the superseded first turn, and the ten other cases correctly had no obsolete label. Independent human sign-off has not been collected.

Twenty of the 50 recall cases ask about preferences (editor or favourite game); none ask about goals. Each clutter case adds the same greeting and farewell. These cases establish robustness to those two trivial messages. They do not exercise conflicting people, a plausible distractor fact, an unknown answer or implicit references. A fresh holdout should cover those behaviours before making a broader claim.

## Measurements

- Temporal answer accuracy: count correct current-value answers among update cases / all 50 update cases. The historical scorer checks a normalized substring and rejects any stale-value mention, including potentially valid historical explanations. Preserve it for reproducing published results.
- Answer recall: correct answers / all designated memory-dependent questions. For a stricter retrieved-and-used metric require annotated evidence in the prompt and a correct answer. Report evidence coverage and answer correctness separately; a correct answer alone does not demonstrate causal use.
- Irrelevant memory retrieval rate: irrelevant retrieved candidates / all retrieved candidates on relevance-labelled cases. Report the number of empty retrievals separately. Archived synthetic outputs lack candidate IDs and relevance judgments.
- Useful memory storage ratio: active atoms judged useful for a defined future query set / all stored atoms at the snapshot. Active/total alone measures active fraction. The archived rows contain counts, without individual usefulness judgments.
- The original paired answers used a shared answer prompt, Llama 3.2 3B, temperature zero, seed 42 and a 30-token answer cap. Raw turns and structured blocks were assembled differently. The old experiment did not enforce a shared byte allowance. Keep that design separate from the source-support study.

## Reproduction

Run python3 evaluation/phase2/audit.py from the repository root. The five-case live dry run uses replay_five.py with the isolated PostgreSQL database and Ollama configured as in Phase 1. It writes its results separately from the archived predictions. The five cases are development diagnostics and do not estimate accuracy on unseen conversations.

## Five-case reconciliation

| Case | Archived structured correct | Live expected in active content | Live expected in prompt | Live structured correct |
|---|---|---|---|---|
| 0 | True | True | True | True |
| 1 | True | False | False | False |
| 2 | True | False | False | False |
| 3 | True | False | False | False |
| 4 | True | False | False | False |

Live totals: stateless 0/5, vector 5/5, structured 1/5. Storage and prompt flags are normalized-text presence checks. Extractor sampling and code both differ or may differ between runs; these observations cannot isolate the cause of changed scores.
