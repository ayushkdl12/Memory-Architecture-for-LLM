# Conversational memory work plan

The research question is whether a structured memory system preserves a user's latest facts across sessions, where it loses them, and how it compares with raw-turn retrieval under the same answer conditions. Keep the no-memory, vector-memory and structured-memory arms. Document QA, QASPER, HotpotQA and quizzes are outside this work plan. Dashboard and retrieval work for conversational memory are in scope.

## Starting evidence

- The [synthetic report](../evaluation/REPORT.md) covers 150 cases. Structured memory scored 120/150 overall and 29/50 on updates. Raw vector retrieval scored 136/150 and 39/50, respectively. The paired McNemar comparison and the active-version filter ablation already exist.
- The full LoCoMo comparison covers 1,986 questions in ten conversations. Its architecture arm ingested supplied observations and events. The [local reader comparison](../evaluation/local_readers/RESULTS.md) is a separate 49-question LoCoMo sample, seven LongMemEval oracle cases and six authored corrections, with four readers and 744 responses overall.
- The project has typed storage, retention weights, a schema dashboard and retrieval traces. Existing latency measurements cover 100, 1,000 and 5,000 atoms. The [blinded review materials](../evaluation/controlled/REVIEW.md) are ready for independent scoring.

## Core phases and acceptance criteria

Weeks are relative to kickoff. Owners below are roles until the team assigns names. Schedule the supervisor draft at least two weeks before the actual deadline.

| Phase | Timing and suggested owner | Work and completion evidence |
|---|---|---|
| 0. Agree scope and freeze | Kickoff · project lead | Record deadline, team hours, named owners and supervisor review date. Establish commit 7516ebb as the comparison point and record a baseline tag when agreed. |
| 1. Verify memory semantics | Week 1 · backend owner | Trace two simultaneous goals, two compatible preferences, a replacement and a repeated value through extraction and storage. Inspect the unique index and versioning key before changing them. The code versions FACT, PREFERENCE, GOAL and RULE. Document intended behaviour and fix demonstrated collisions. Verify stored columns, priority labels and retention defaults against the proposal. Log atom creation on 50 trivial messages, including one-word answers. Exercise one provider swap through the existing interface and record configuration, model digests and test results. |
| 2. Audit the benchmark and scorer | Weeks 1–2 · evaluation owner | Hand-check 15 saved scenarios across the three groups. Check expected latest values, evidence IDs and whether the recall group actually covers preferences and goals. Export one row per case and arm. Reconcile a five-case dry run with original predictions. Define denominators for temporal accuracy, memory recall, irrelevant retrieval and useful storage. Record which metrics need new relevance labels. |
| 3. Explain errors and run targeted comparisons | Weeks 2–3 · backend and evaluation owners | For every failed correction, record the first failure at extraction, active storage, retrieval, prompt inclusion or answering. Fix on development examples, then evaluate on a new untouched set. Add retention-on/off and priority-first/shuffled comparisons with identical inputs and budgets. Report paired counts, group variability and conversation-level uncertainty where applicable. Measure the requested 500- and 2,000-atom points alongside 5,000 under the same protocol; report median and p95 for extraction and retrieval. |
| 4. Validate benchmark and dashboard claims | Weeks 2–3 · evaluation and UI owners | Reconcile full LoCoMo accuracy by question type and evidence Recall@8, Hit@8 and MRR@8 with saved predictions. Label annotation-based ingestion explicitly. Inspect one update across the transcript, active inventory, retrieval trace and final reply. Record whether the dashboard refreshes automatically and under what trigger. Capture screenshots for the defense. |
| 5. Independent review | Start in week 2 · two reviewers and evaluation owner | Use the two existing randomized sheets, each covering the same 72 replies. Check institutional requirements and keep reviewers blind to system identity. Before scoring, define how the factual-consistency rubric maps to MCS. Collect both sheets independently. Report observed agreement and weighted Cohen’s kappa per ordinal dimension; document undefined values. Calibrate a judge on ten examples and compare it against independent human labels on separate cases. |
| 6. Report, release and defense | Start week 3 · writing lead and whole team | Reconcile the report with the verified schema, actual settings, measured targets and independent ratings. Document temporal-memory related work, including Zep/Graphiti. Link each result to its input, command and scored output. Reproduce the results from a clean checkout, prepare slides and a fallback demo video, then rehearse with one successful update and one traced failure. |

## Research extensions if time permits

1. Expand LongMemEval updates and temporal reasoning to a prespecified sample with distractor sessions and original question dates. Freeze the selection before scoring.
2. Compare Mem0 on the same histories, answer model, context budget and scorer. Record ingestion and query cost separately.
3. Compare a hosted reader with the frozen local contexts when account quota and cost are confirmed. Attribute extraction and answer-model changes separately.
4. Release reusable fixtures, reproduction commands and dataset attribution. Keep proprietary credentials and private review sheets outside the release.

The first engineering handoff is a reproducible two-goal or multi-preference case with its active rows before and after the second statement. That evidence determines whether the index, normalization rule or report wording needs to change.
