# Collaboration tracking — Memory Architecture for LLM

Branch: `feat/deepseek-r1-ollama-models` · Role: Xtensap (senior AI/ML engineer collaboration)

## Who owns what

| Contributor | Git identities seen | Scope |
|---|---|---|
| Prior principal (`ayushkdl12`) | `ayushkdl12`, `aayushkdl12`, `Aayush Kandel` | Original architecture, backend, frontend, Phases 1–6 evaluations, DeepSeek-R1 model documentation. |
| Xtensap (current) | this branch | Newer-model evaluation on identical frozen data; thinking-model extraction fix; benchmark reports; README guides. |

"Your Name <you@example.com>" commits (`13d14a2`, `770dcb0`) are test commits
with no code change of substance — left as-is for history integrity.

## Task board

### Completed by prior work (verified in git, ≤ `cdbe87e`)
- [x] 11-table PostgreSQL schema + ORM mirror (`db/schema.sql`)
- [x] FastAPI backend: extractor, temporal versioning, retention, retrieval, context assembly
- [x] Next.js chat UI + memory dashboard + /evaluation page
- [x] Phase 1–2: storage/extraction checks; 150-case synthetic benchmark (0/136/120)
- [x] Phase 3: failure diagnosis on 30-case holdout; memory gains on replacement/compatible/negation (`compare_runs.py`)
- [x] Phase 3B: four-arm audit (memory 147, memory_quotes 150/150 on replay); ablations; scale benchmark
- [x] Phase 4: LoCoMo-MC10 reconciliation (1986 Q) + LongMemEval verification
- [x] Phase 5: document study (QASPER/HotpotQA held-out slices)
- [x] Phase 6: report/defense artifacts; `e38f7be` DeepSeek-R1 8b/14b hardware documentation

### Completed by Xtensap (this branch, uncommitted → commit on review)
- [x] Thinking-model extraction fix in `backend/app/services/ollama.py`
      (`think=False` for deepseek-r1/qwen3 + `thinking`-field JSON fallback)
- [x] Unit tests `test_complete_json_disables_thinking_for_r1`,
      `test_complete_json_falls_back_to_thinking_field` (`backend/tests/test_ollama_llm.py`)
- [x] Dataset/persona consistency audit: synthetic 150 (50/50/50), pilot 15,
      holdout 30 (6×5), local_readers frozen 62×3 — identical files reused
- [x] Offline audit re-verification: phase2 (0/136/120), phase3 compare,
      phase3b four-arm audit, phase4 LongMemEval verify
- [x] Scale benchmark (`evaluation/phase3b/scale_benchmark_new_models.py`):
      9.8 / 12.4 / 17.6 ms median @ 100/1k/5k atoms
- [x] Reader benchmark deepseek-r1:8b complete (186/186): correction
      0/6·6/6·1/6; LongMemEval F1 .042/.129/.212; LoCoMo 3/49·4/49·7/49
- [x] `evaluation/local_readers/report_new_models.py` (validator + report;
      baseline `RESULTS.md` untouched)
- [x] `evaluation/phase3b/run_new_models_extraction.py` + scorer; deepseek-r1:8b
      pilot (12 cases) memory 12/12, memory_quotes 12/12, vector 8/12,
      stateless 0/12; stored/injected 12/12; extraction median 16 s, p95 106 s
      (commit `49f965f`). Remaining models run sequentially from the same script.
- [x] README.md evaluation/contributors section; evaluation/README.md commands
- [x] Reader benchmark for all four new models complete (744/744) and
      validated; `RESULTS_NEW_MODELS.md` generated (r1:8b 3/4/7 of 49 LoCoMo,
      r1:14b 3/4/4, gemma4:12b 25/26/32, qwen3.8:27b 14/8/13)

### In progress / next on this branch
- [ ] Extraction benchmark: deepseek-r1:14b, gemma4:12b, qwen3.8:27b pilot runs
      queued after the 8b run; synthetic 150 + holdout 30 per new model still open
- [ ] `report_new_models.py` -> `RESULTS_NEW_MODELS.md` once the reader has all
      744 rows
- [ ] Final comparison table vs `llama3.2:3b` baselines; update root README numbers

### Blocked by hardware (not code)
- DB-backed harnesses (`synthetic/experiment.py`, `phase3/run.py`,
  `phase3b/four_arm_runner.py`) need PostgreSQL + a disposable DB; Postgres
  was not running on this machine. `llama3.2:3b` not pulled locally.

## Conventions to keep
- No new top-level folders: script in the existing phase folder, raw rows in
  `runs/` or the phase's `*.jsonl`, summaries as `RESULTS*.md`.
- Never overwrite historical predictions; new model runs write new files and
  state deviations in the runner docstring.
- Same case files, prompts, scorers, seeds (42) for every model comparison.
