# Local answer-model comparison

744 new local generations using the same stored context per question and memory condition across readers.

| Benchmark | Model | No memory | Vector | Architecture |
|---|---|---:|---:|---:|
| Corrected facts | llama3.2:3b | 0/6 | 4/6 | 3/6 |
| Corrected facts | qwen3:4b | 0/6 | 0/6 | 0/6 |
| Corrected facts | qwen2.5-coder:1.5b | 0/6 | 3/6 | 3/6 |
| Corrected facts | gemma3:1b | 0/6 | 6/6 | 4/6 |
| LongMemEval oracle | llama3.2:3b | 0.045 F1 (0/7 exact) | 0.175 F1 (0/7 exact) | 0.292 F1 (1/7 exact) |
| LongMemEval oracle | qwen3:4b | 0.000 F1 (0/7 exact) | 0.000 F1 (0/7 exact) | 0.000 F1 (0/7 exact) |
| LongMemEval oracle | qwen2.5-coder:1.5b | 0.034 F1 (0/7 exact) | 0.155 F1 (0/7 exact) | 0.143 F1 (1/7 exact) |
| LongMemEval oracle | gemma3:1b | 0.102 F1 (0/7 exact) | 0.295 F1 (1/7 exact) | 0.190 F1 (1/7 exact) |
| LoCoMo-MC10 | llama3.2:3b | 6/49 | 5/49 | 10/49 |
| LoCoMo-MC10 | qwen3:4b | 4/49 | 5/49 | 4/49 |
| LoCoMo-MC10 | qwen2.5-coder:1.5b | 4/49 | 5/49 | 9/49 |
| LoCoMo-MC10 | gemma3:1b | 8/49 | 4/49 | 9/49 |

## Free-response completion

| Model | Nonempty finals out of 39 | Responses at token limit |
|---|---:|---:|
| llama3.2:3b | 39/39 | 2 |
| qwen3:4b | 0/39 | 39 |
| qwen2.5-coder:1.5b | 39/39 | 1 |
| gemma3:1b | 39/39 | 2 |

## Protocol and limits

- On these same LoCoMo examples, choosing the shortest option without reading the question gets 30/49 correct.
- **Corrected facts** uses six scripted updates. A correct reply contains the current value and omits the old value.
- **LongMemEval** uses the seven saved oracle evidence-session cases. Scores are mean per-question lexical token F1 and exact match. The saved questions omit the original question date. All readers received the same undated question. These scores use a different prompt from the original pilot.
- **LoCoMo** uses one deterministically sampled question per available conversation and category. Vector contexts use archived top-turn rankings. Architecture contexts use the current retrieval code on supplied observations and events. This grants the architecture access to curated annotations. The answer choices can also reveal the correct option.
- Each arm received up to 768 UTF-8 bytes of memory. No-memory received an empty context. The reader was changed independently of extraction, embedding and ranking. Generation used temperature 0, seed 42, a 4096-token context and up to 96 output tokens. Qwen3 free-response generation shared the 96 tokens between reasoning and the final answer. Only its final-answer field was scored. Empty finals count as misses. Thinking was disabled for constrained letter choices. LoCoMo enforced a JSON letter choice.
- Samples are small, selected and single-run. Lexical F1 can miss paraphrases, abstentions and preferences. These results support comparisons within this run.

## Reproduce

With local Ollama running and the listed models installed, execute these from the repository root. The runner reuses completed predictions with matching fingerprints. For a fresh experiment, run in a clean copy with no predictions file.

```sh
python3 evaluation/local_readers/run.py
python3 evaluation/local_readers/report.py
```

## Installed model digests

- `llama3.2:3b` — `a80c4f17acd55265feec403c7aef86be0c25983ab279d83f3bcd3abbcb5b8b72`
- `qwen3:4b` — `359d7dd4bcdab3d86b87d73ac27966f4dbb9f5efdfcc75d34a8764a09474fae7`
- `qwen2.5-coder:1.5b` — `d7372fd828518a4d38b1eb196c673c31a85f2ed302b3d1e406c4c2d1b64a0668`
- `gemma3:1b` — `97558784bdc9175075a72655bf360b15da17df6b3b9e5182af9f8c0c8e58ba7c`

Generation stop reasons: {'stop': 700, 'length': 44}.

## Qwen3 budget check

A separate one-case diagnostic reran the first correction case with 1,024 generated tokens. These three generations are excluded from the main scores.

| Condition | Returned a final answer | Correct current value | Generated tokens |
|---|---:|---:|---:|
| none | True | False | 468 |
| vector | True | True | 308 |
| architecture | True | False | 550 |
