# LoCoMo-MC10 dialogue retrieval baseline

| Official type | Questions | Correct | Accuracy | Evidence-scored | Recall@8 | Hit@8 | MRR@8 |
|---|---:|---:|---:|---:|---:|---:|---:|
| Overall | 1986 | 798 | 40.2% | 1982 | 0.407 | 0.459 | 0.259 |
| adversarial | 446 | 68 | 15.2% | 446 | 0.296 | 0.303 | 0.152 |
| multi_hop | 321 | 91 | 28.3% | 321 | 0.503 | 0.536 | 0.339 |
| open_domain | 841 | 479 | 57.0% | 841 | 0.502 | 0.514 | 0.303 |
| single_hop | 282 | 128 | 45.4% | 282 | 0.255 | 0.511 | 0.243 |
| temporal_reasoning | 96 | 32 | 33.3% | 92 | 0.200 | 0.293 | 0.133 |

All ten conversations were scored independently. Retrieval used cosine similarity over dated dialogue turns with speaker names and text, using Ollama all-minilm. Llama 3.2 3B saw eight turns and the ten original choices. Temperature was zero, seed 42, and decoding was constrained to one choice. The evaluation used the official question_type labels. Image pixels and image captions were omitted.

Answer accuracy uses every question. Retrieval metrics are per-question macro averages over questions with at least one resolvable annotated turn. Compound and zero-padded IDs were normalized. Recall measures the fraction of annotated turns found, hit measures whether any appeared, and reciprocal rank uses the first matching turn. All retrieval metrics are truncated at eight. Adversarial annotations may identify related turns without supporting an answer.

This is a raw-turn semantic baseline. The experiment bypasses PostgreSQL, memory extraction, temporal updates, retention, and the application prompt builder. It establishes a comparison point for the full agent.

Reproduce from the repository root with a running Ollama server and the two installed models. Download the [official transformed JSONL](https://huggingface.co/datasets/Percena/locomo-mc10/blob/7d59a04/transformed/locomo_mc10_with_name.json). The runner resumes completed question IDs from predictions.jsonl. Use an empty output directory copy of the scripts at the same project depth for a fresh run.

```sh
backend/.venv/bin/python evaluation/locomo/run.py /path/to/locomo_mc10_with_name.json
python3 evaluation/locomo/summarize.py
```

## Stored-memory snapshot on conversation 26

The read-only database snapshot contained 209 atoms in 19 sessions. One was active, 206 were archived and two were inactive with ACTIVE retention status. This run embeds the single eligible atom afresh, applies the configured 0.12 threshold and uses the project's memory-context builder. It isolates this conversation and omits web search. The original ingestion mode is unverified. This is a post-retention snapshot evaluation, not an ingestion replay or an ablation of retention alone.

| Official type | Questions | With memory | Snapshot correct | Snapshot accuracy | Raw-turn correct | Raw-turn accuracy |
|---|---:|---:|---:|---:|---:|---:|
| Overall | 199 | 166 | 49 | 24.6% | 80 | 40.2% |
| adversarial | 47 | 45 | 12 | 25.5% | 10 | 21.3% |
| multi_hop | 37 | 29 | 3 | 8.1% | 10 | 27.0% |
| open_domain | 70 | 58 | 23 | 32.9% | 42 | 60.0% |
| single_hop | 32 | 24 | 8 | 25.0% | 15 | 46.9% |
| temporal_reasoning | 13 | 10 | 3 | 23.1% | 3 | 23.1% |

Turn-level retrieval labels are available for raw dialogue. The stored atoms lack verified turn-level provenance, so the raw-turn retrieval metrics must not be attributed to the snapshot.

## Interpretation

Across the 1540 non-adversarial questions, 730 were correct (47.4%). All 446 adversarial questions have the keyed answer ‘Not answerable’. A correct adversarial choice therefore does not demonstrate recall of a specific fact.

The transformed question-type labels are reproduced verbatim. For example, the publisher labels conv-26_q0 (a date question) multi_hop. Interpret the by-type table using this dataset-specific convention.

Input SHA-256 fingerprints

- Official transformed JSONL at revision 7d59a04 — f40bfcae483766c92418a0ad436315c07a9cf9d709a0b1858451583b88acd126
- Local raw conversations — 79fa87e90f04081343b8c8debecb80a9a6842b76a7aa537dc9fdf651ea698ff4

Among non-adversarial questions with scorable evidence where at least one annotated turn appeared in the top eight, the model answered 492/775 correctly (63.5%).

Among non-adversarial questions with scorable evidence where no annotated turn appeared in the top eight, the model answered 237/761 correctly (31.1%).
