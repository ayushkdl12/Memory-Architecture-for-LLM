# Local answer-model comparison — newer Ollama models (Xtensap)

744 generations on the SAME frozen contexts as RESULTS.md (62 cases x 3 arms x 4 models). Compared against the baseline `llama3.2:3b / qwen3:4b / qwen2.5-coder:1.5b / gemma3:1b` in `RESULTS.md`.

| Benchmark | Model | No memory | Vector | Architecture |
|---|---|---:|---:|---:|
| Corrected facts | deepseek-r1:8b | 0/6 | 6/6 | 1/6 |
| Corrected facts | deepseek-r1:14b | 0/6 | 6/6 | 3/6 |
| Corrected facts | gemma4:12b | 0/6 | 5/6 | 4/6 |
| Corrected facts | qwen3.8:27b | 0/6 | 4/6 | 3/6 |
| LongMemEval oracle | deepseek-r1:8b | 0.042 F1 (0/7 exact) | 0.129 F1 (0/7 exact) | 0.212 F1 (1/7 exact) |
| LongMemEval oracle | deepseek-r1:14b | 0.060 F1 (0/7 exact) | 0.226 F1 (0/7 exact) | 0.174 F1 (0/7 exact) |
| LongMemEval oracle | gemma4:12b | 0.026 F1 (0/7 exact) | 0.200 F1 (1/7 exact) | 0.143 F1 (1/7 exact) |
| LongMemEval oracle | qwen3.8:27b | 0.034 F1 (0/7 exact) | 0.192 F1 (0/7 exact) | 0.148 F1 (0/7 exact) |
| LoCoMo-MC10 | deepseek-r1:8b | 3/49 | 4/49 | 7/49 |
| LoCoMo-MC10 | deepseek-r1:14b | 3/49 | 4/49 | 4/49 |
| LoCoMo-MC10 | gemma4:12b | 25/49 | 26/49 | 32/49 |
| LoCoMo-MC10 | qwen3.8:27b | 14/49 | 8/49 | 13/49 |

## Free-response completion and latency

| Model | Nonempty finals /39 | At token limit | Median s | Mean s |
|---|---:|---:|---:|---:|
| deepseek-r1:8b | 34/39 | 5 | 0.3 | 3.0 |
| deepseek-r1:14b | 38/39 | 4 | 1.8 | 25.6 |
| gemma4:12b | 36/39 | 2 | 3.4 | 5.7 |
| qwen3.8:27b | 30/39 | 0 | 61.1 | 107.3 |

## Protocol and limits

- Identical inputs, `reader_prompt()`, `score()`, arm order (seeded shuffle by case key), temperature 0, seed 42, num_ctx 4096 as `run.py`.
- Documented deviation: free-text `num_predict` 96 -> 512 and `think=False` for thinking models, so the SCORED final answer (not reasoning) is measured — the exact qwen3:4b failure mode in RESULTS.md. LoCoMo keeps 96 + JSON letter enum, `think` unchanged from baseline semantics.
- Same limits as RESULTS.md: small selected single-run samples; LoCoMo architecture arm benefits from curated annotations; shortest-option baseline 30/49.

## Reproduce

```sh
python3 evaluation/local_readers/run_new_models.py
python3 evaluation/local_readers/report_new_models.py
```

## Installed model digests

- `deepseek-r1:8b` — `6995872bfe4c521a67b32da386cd21d5c6e819b6e0d62f79f64ec83be99f5763`
- `deepseek-r1:14b` — `c333b7232bdb521236694ffbb5f5a6b11cc45d98e9142c73123b670fca400b09`
- `gemma4:12b` — `6114515d63c17436a7c0417d82820ac65ad643e2806c5a3c89cb62846436ed0b`
- `qwen3.8:27b` — `aaee06c39dcf2437cde036998d960e1fc1494b8191be7cc9657d01e509097813`

Generation stop reasons: {'stop': 720, 'length': 11, 'api_error': 13}.
