# Conversational memory project: agent handoff

Use the shared instructions below followed by **one phase prompt** per assignment. Phases 0–6 follow MEMORY_WORK_PLAN.md. Start new engineering work at Phase 3. Give each agent the current working tree or a reviewed commit containing it; the earlier GitHub baseline alone lacks the later local experiments.

## Shared instructions to paste

> Work in the memory-agent repository. Read docs/MEMORY_WORK_PLAN.md, this phase's inputs and its saved outputs first. Identify the baseline commit and any uncommitted changes. State the claim being tested, the input, and the observable success criterion before editing. Preserve historical results and create a distinct artifact for a new run. Use an isolated evaluation database for tests and synthetic data for diagnostics. Keep answer labels out of extraction, ranking and prompts. Report commands, settings, exact sample sizes, failures, changed files and limitations. Mark separately what was observed, inferred, and still requires people or access. Hand the reviewer the raw records as well as the summary.

## 0. Scope and baseline — project lead

> Inventory implemented components, freeze the current code and experiment settings, and agree the question and deadline with the project owner. Produce a manifest with commit, dirty diff or file hashes, model digests, seeds, context and generation budgets. Verify that another checkout can identify the exact version. Keep document QA outside this study.

Inputs: docs/MEMORY_WORK_PLAN.md and evaluation/phase2/manifest.json. Historical comparisons use 7516ebb plus the applicable working-tree changes. Hashes identify a revision but cannot reconstruct missing source; transfer the actual patch too.

## 1. Storage and extraction — backend engineer

> Trace two independent goals, two preferences, a repeated event and a correction from raw messages through proposals, validation and storage. Check which record ID is preserved. Test filler replies, source attribution, and real vector-provider interchangeability. Record settings and run the complete suite. Explain where deterministic rules assist the model.

Inputs: backend/app/services/{extractor,temporal}.py and evaluation/phase1/. Acceptance evidence: stored values and IDs, optional provider class actually instantiated, counts of passing and skipped tests. The existing six-turn verification is development evidence.

## 2. Benchmark integrity — evaluation engineer

> Reconcile saved answers against all 150 fixtures and their reference turns. Review 15 cases across groups and templates. Export a row per question and arm. Document missing labels, ambiguous scores, and template coverage. Use identical item IDs for comparisons.

Run python3 evaluation/phase2/audit.py. Expected historical totals: 450 paired rows, with 0, 136 and 120 correct for no memory, vector and structured arms. Read evaluation/phase2/README.md before interpreting these totals. Use independent human review for claims of human sign-off.

## 3. Failure diagnosis and intervention — researcher

> Start with the first failing development case. Capture raw model proposals, validated atoms, active versions, ranked candidates, exact serialized reader context and reply. Identify the earliest observed failure. Fix the general mechanism, add a regression example using different values, rerun all three arms, and preserve both wins and regressions. For a correction, assert the new value appears AND the old value is absent from the final prompt. Report existing-record migration separately.

Use evaluation/phase3/run.py and backend/tests/test_extractor.py. The five-case runner currently logs proposals, accepted atoms, counts, contexts and answers; instrument ranked IDs or version links when needed. For the next research experiment follow evaluation/source_support/protocol.md: independent author, 30 unseen conversations, raw/atoms/atoms-with-their-own-quotes, same byte budget and reader. Freeze the holdout before tuning. Follow with matched retention and ordering ablations and latency at 500, 2,000 and 5,000 atoms. Report paired disagreements and uncertainty across conversations.

## 4. Benchmark and interface validation — evaluation/UI engineer

> Reconcile LoCoMo scores per question type and evidence recall, hit rate and reciprocal rank against the prediction files. Document the supplied-observation ingestion path. Open a dashboard case, follow its evidence to the original turn, and compare what is displayed with the recorded prompt. Test the refresh trigger and save screenshots with case IDs.

Inputs: evaluation/locomo/, frontend/app/evaluation/, frontend/public/locomo-traces.json. Keep the full 1,986-question run and 49-question reader sample labelled separately.

## 5. Blinded research and market validation — study coordinator

> Give the two independent reviewers their existing 72-reply sheets and scoring instructions. Hide arm identity. Gather labels before opening results. Report denominators, observed agreement and weighted kappa by dimension. Record disagreements. For the inspector pilot recruit developers, counterbalance ordinary logs and inspector tasks, and measure time to a verified correct diagnosis and actual repeat use.

Use evaluation/controlled/REVIEW.md and evaluation/source_support/protocol.md. A model can prepare anonymized files and compute statistics. Only actual reviewers and participants can supply the human and adoption evidence.

## 6. Reproduction, report and defense — release reviewer

> From a clean checkout reproduce a small diagnostic. Verify every reported number against raw rows, document provenance and licenses, and separate local pilots, human studies and untested claims. Produce release instructions, a results table, one success trace and one failure trace for the defense. Keep API credentials and private study records out of the release.

Use evaluation/REPORT.md, evaluation/local_readers/RESULTS.md and docs/MEMORY_FLOW.md. For extensions, expand LongMemEval with original question dates, compare an established system under matched budgets, then test a hosted reader if quota permits. Relevant prior work: [LoCoMo](https://aclanthology.org/2024.acl-long.747/), [LongMemEval](https://arxiv.org/abs/2410.10813), [Mem0](https://arxiv.org/abs/2504.19413), [Zep](https://arxiv.org/abs/2501.13956).

## Commands and final independent review

From the root, with local Ollama, llama3.2:3b, all-minilm, project dependencies and the named disposable databases available:

~~~sh
python3 evaluation/phase2/audit.py
DATABASE_URL=postgresql+psycopg2:///memory_phase1_20261210 LLM_PROVIDER=ollama backend/.venv/bin/python evaluation/phase3/run.py editor_fix
(cd backend && DATABASE_URL=postgresql+psycopg2:///memory_eval_followup_20261201 LLM_PROVIDER=ollama .venv/bin/python -m pytest -q)
~~~

The replay rewrites its selected output file. For independent reproduction, run it in a separate checkout with the same code. Install optional Chroma in the test environment to exercise both providers.

> Independent reviewer: inspect the patch and evidence before reading the author's interpretation. Recompute the paired scores, check case IDs and source roles, inspect a failed case and a successful one, and compare old and new prompts verbatim. Flag data leakage, missing historical inputs, uncontrolled decoding, absent provider checks, and claims inferred from hand-authored examples. Reproduce each material issue, propose the smallest repair, and rerun the affected tests plus the matched comparison. Deliver findings ranked by impact, commands and an explicit list of unresolved items. Preserve the original evidence.
