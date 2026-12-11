# Does showing the original statement reduce wrong-person and stale answers?

## Before the two-week study

Owner roles: one implementer, one independent dialogue author, one blinded reviewer. The implementer may use the six published correction cases for development. Prior exposure makes them unsuitable as unseen test cases. Record the Git revision and uncommitted source hashes, model and embedding digests, prompt, decoding options, database schema, scorer and budget before receiving the holdout. Keep a dated copy of this protocol. Amendments after inspecting answers belong in an exploratory analysis.

## Days 1–3: authoring and baseline

The author writes 30 independent fictional conversations, six per primary category: value replacement, two people sharing a topic, compatible preferences, negation and missing information. Include paraphrases, distractors and delayed updates. Give each conversation one question. Record session/turn IDs, person, reference answer or abstention, supporting turn IDs and any stale or wrong-person values. Store references separately from runner inputs. A second person checks the labels before inference. Thirty cases constitute a feasibility pilot.

## Days 4–7: paired replay

Ingest each raw conversation in its own transaction, in chronological order, without questions or labels. Save model proposals, accepted atoms with IDs and quotes, active inventory and ranked IDs. Answer each question independently under three arms: cosine-ranked raw turns; ranked active atoms; the same ranked active atoms with each atom's own source quotation. For the last two arms freeze ingestion and rankings once per case. Join quotes by atom ID. If the quote is absent, log that fact. Do not fill it with an independently retrieved turn. Preserve source speaker and turn identity in the evidence trace. Use the same reader, instructions and maximum context allowance (768 UTF-8 bytes); record actual bytes and tokens, which can differ. Log evidence omitted by the cap, first-token and total latency. Shuffle arm order with a fixed seed. Use two prespecified seeds to check generation sensitivity if resources permit. Record API failures separately from incorrect answers.

The historical hybrid pilot packs raw turns before quotes and truncates the joined block. Its score cannot isolate the effect of attaching an atom's original quotation. Before holdout ingestion, verify the new arm's actual serialized prompt on development cases.

## Days 8–10: blinded scoring and decision

Give the reviewer question, dialogue and anonymized replies in random order. Hide model, arm and retrieval traces. Mark current-value correctness, stale assertion, wrong-person assertion, unsupported assertion and appropriate abstention separately. Mentioning an old value accurately as history is not a stale assertion. Report each numerator and denominator (including missing-information cases separately), per-category outcomes, paired wins/losses and conversation-level bootstrap intervals. Aggregate seeds within a conversation before resampling.

Trace each error to the earliest observable stage: extraction, validation/write, version selection, retrieval, packing or generation. Use “undetermined” when logs cannot establish the cause. Report changes in answer quality alongside p95 latency, prompt tokens and ingestion time. Agree acceptable latency and accuracy tradeoffs with the intended user before results are visible. Advance to a larger independent replication only if the quote arm improves targeted errors at acceptable cost. Otherwise publish the failure analysis and test the inspector hypothesis.

## Independent product study

Recruit three to five developers who already troubleshoot conversational agents. Ask for their most recent stale-memory incident, tools used, time spent and consequences. Use synthetic traces until a team explicitly approves other data. For each participant, assign comparable incidents to ordinary logs and the inspector; counterbalance order and task assignment. Record diagnosis, time to correct diagnosis, unresolved cases and misleading explanations. Verify diagnosis against a known cause before rewarding speed. Ask whether the team will install the tool on one workflow and use it a second time. Record actual repeat use and integration friction. Positive interview comments alone do not establish adoption or willingness to pay.
