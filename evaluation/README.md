# Reproducing the memory and document experiments

Run the commands below from the repository root with the backend virtual environment, PostgreSQL 17, and local Ollama models `llama3.2:3b` and `all-minilm`. Set `DATABASE_URL` to an empty disposable PostgreSQL database and `VECTOR_STORE_DIR` to a temporary directory. Set `LLM_PROVIDER=ollama`. The application creates its ORM tables during initialization. Use separate disposable databases when running experiments concurrently.

## Conversational memory

The raw data file belongs at `data/locomo10.json`. The public MC10 question file is JSON Lines despite its filename. The raw and multiple-choice file hashes and the pinned dataset revision are in the [baseline report](locomo/RESULTS.md).

```sh
backend/.venv/bin/python evaluation/locomo/run.py /path/to/locomo_mc10_with_name.json
backend/.venv/bin/python evaluation/locomo/replay.py /path/to/locomo_mc10_with_name.json
backend/.venv/bin/python evaluation/locomo/compare.py /path/to/locomo_mc10_with_name.json
backend/.venv/bin/python evaluation/synthetic/experiment.py pilot
backend/.venv/bin/python evaluation/synthetic/experiment.py test
backend/.venv/bin/python evaluation/synthetic/version_ablation.py
backend/.venv/bin/python evaluation/performance/retrieval.py
```

The comparison runner verifies the official question file fingerprint, joins the two saved retrieval arms by question ID, runs the closed-book model once per missing question, and exports the results to the app’s /evaluation page. It selects the before-retention replay as the primary architecture condition. Invalid outputs count as incorrect. Paired intervals resample conversations with replacement and preserve all answers within a sampled conversation.

The conversational runs resume from their own JSONL files. To reproduce from scratch, use a separate project copy with empty result files and retain the original results for comparison. The replay publishes each conversation after completing both conditions. Each conversation runs in a rollback-only transaction. Synthetic case selection and answer decoding use fixed seeds. Extraction uses the application's ordinary model settings, so repeat runs can yield different atoms.

The historical one-active-atom snapshot in `locomo/snapshot_predictions.jsonl` was captured before the retention update. Its runner expects that specific database state. The new paired replay rebuilds atoms in an isolated database.

### Follow-up design for a stronger architecture claim

Give vector memory and the architecture the same raw conversation at ingestion. Use the live extractor for the architecture. For all three answering conditions, fix the model digest, instructions, decoding settings, answer-choice order and output format. Supply an empty context to the closed-book condition. Give both retrieval systems the same maximum context-token budget. Keep questions, choices and reference labels out of each ingestion step. Keep retrieval access counters from one test question from affecting later questions.

Use whole conversations for development and holdout selection. The ten conversations already examined are a diagnostic set for further tuning. Reserve fresh conversations for the final test. Report overall and non-adversarial accuracy, adversarial abstention accuracy, matched wins and losses, and conversation-level uncertainty. Record context tokens, end-to-end answer latency, and separate ingestion time and storage. A vector lookup over the same extracted atoms is an additional ablation that can isolate the contribution of ranking and temporal filtering.

For the conversational-quality claim, replay identical multi-session scripts and allow each system to generate free-text replies. Include a corrected fact, an occasion for a helpful follow-up, and an occasion when bringing up an old fact would be irrelevant. Randomize and anonymize replies for two independent raters. Score factual currency, relevance of recalled details, appropriateness of follow-up and professional tone separately. Record disagreements and report the number of evaluated conversations alongside preference rates.

## Document study

The authored document workflow exercises upload, answering, notes, and quiz generation. The public QA experiment uses the Hugging Face dataset server's rows endpoint. Download rows 0–11 and 12–23 for each dataset to a local directory. Store the first slice as `qasper.json` and `hotpot.json` and the second as `qasper_holdout.json` and `hotpot_holdout.json`. For QASPER use config `qasper` and split `test`. For HotpotQA use config `distractor` and split `validation`. [QASPER](https://huggingface.co/datasets/allenai/qasper) · [HotpotQA](https://huggingface.co/datasets/hotpotqa/hotpot_qa)

```sh
backend/.venv/bin/python evaluation/study/check.py
backend/.venv/bin/python evaluation/study/public_qa.py /path/to/slices --holdout --verified
python3 evaluation/report.py
```

The final command validates question IDs and paired counts and generates the Markdown report and LaTeX chapter. API smoke tests are in the backend pytest suite. The study checks capture generated output for review. HTTP success alone does not establish factual correctness.
