# Publication assessment

The work is within the subject areas of dialogue systems, information retrieval and evaluation. A feasible paper is an empirical failure analysis of how small local models lose corrected facts between extraction, versioning, retrieval and generation. ACL Rolling Review invites original research, including engineering experiments, software contributions and negative results. Actual eligibility depends on the chosen venue, author requirements, prior publication, submission format and reviewing policies. Acceptance requires peer review. [ACL Rolling Review call](https://aclrollingreview.org/cfp)

## Research question

Under a fixed answer model and context budget, when does conversion from raw conversation to structured memory cause a corrected value to disappear, and when does providing source excerpts recover it? Separate failures by the first stage where the value disappears. Report cases where the value reaches the prompt and the generator still answers incorrectly.

## Positioning

LoCoMo already provides an evaluation of conversational memory. Mem0 already studies extraction, consolidation and retrieval, and Zep studies temporal memory. A paper should compare the proposed tracing method and its findings with this work and with existing interactive memory analytics. A working inspector alone establishes engineering feasibility. Originality requires a specific comparison to prior methods and a reproducible finding. [LoCoMo](https://aclanthology.org/2024.acl-long.747/) · [Mem0](https://arxiv.org/abs/2504.19413) · [Zep](https://arxiv.org/abs/2501.13956)

## Evidence before submission

1. Freeze the hypothesis, scorer, model digests, context allowance and holdout conversations. Keep the six correction cases as development diagnostics once their results have been inspected.
2. Evaluate on a larger independent set with distractor sessions, realistic paraphrases, corrections, genuinely missing values and historical-time questions. Include raw retrieval, structured atoms, the hybrid and an established memory system with comparable model and token budgets.
3. Report paired outcomes and conversation-level uncertainty. Audit exact-match disagreements blind to system identity. Break latency into ingestion, retrieval, first token and generation. Give the fraction of stale values in the context as well as the fraction of stale final answers.
4. Ablate source validation, versioning, and raw fallback independently. Include a second extractor or answer model to test whether failures generalize beyond Llama 3.2 3B.
5. If claiming professional tone or appropriate initiative, complete the two independent human reviews and report agreement. Document consent and any applicable institutional review requirements before collecting new human data.
6. Document dataset licenses, attribution, artifact versions and limitations. Check the selected venue’s anonymity, AI-assistance and author eligibility policies before submitting.
