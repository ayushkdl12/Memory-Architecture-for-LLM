"""Xtensap: reader comparison including the NEWER Ollama models.

Validates evaluation/local_readers/predictions_new_models.jsonl against the
EXACT frozen fixtures of run.py (same 62 cases x 3 arms) and writes
RESULTS_NEW_MODELS.md. The baseline predictions.jsonl / RESULTS.md are
never touched. Fails loudly if any expected (model, case, arm) row is
missing, duplicated, or its context/score does not reproduce.
"""
import json
from collections import Counter
from statistics import mean, median
from pathlib import Path

import run as frozen  # identical cases()/score()/reader_prompt() as baseline

OUT = Path(__file__).resolve().parent
MODELS_NEW = ("deepseek-r1:8b", "deepseek-r1:14b", "gemma4:12b", "qwen3.8:27b")
SRC = OUT / "predictions_new_models.jsonl"


def report():
    fixtures = {(dataset, key): (question, contexts, ref, stale)
                for dataset, key, question, contexts, ref, stale in frozen.cases()}
    expected = {(d, k, m, a) for d, k in fixtures for m in MODELS_NEW for a in frozen.ARMS}
    rows = {}
    for line in SRC.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        key = (row["dataset"], row["case"], row["model"], row["arm"])
        if key in rows:
            raise ValueError(f"Duplicate: {key}")
        question, contexts, ref, stale = fixtures[key[:2]]
        assert row["context"] == contexts[key[-1]], key
        assert row["reference"] == ref and row["question"] == question, key
        for k, v in frozen.score(key[0], row["answer"], ref, stale).items():
            assert row[k] == v, (key, k, row[k], v)
        rows[key] = row
    if set(rows) != expected:
        missing = expected - set(rows)
        raise ValueError(f"Missing {len(missing)} matched responses, e.g. {sorted(missing)[:3]}")

    text = ["# Local answer-model comparison — newer Ollama models (Xtensap)", "",
            f"{len(rows)} generations on the SAME frozen contexts as RESULTS.md "
            "(62 cases x 3 arms x 4 models). Compared against the baseline "
            "`llama3.2:3b / qwen3:4b / qwen2.5-coder:1.5b / gemma3:1b` in `RESULTS.md`.",
            "", "| Benchmark | Model | No memory | Vector | Architecture |",
            "|---|---|---:|---:|---:|"]
    for dataset, label in [("correction", "Corrected facts"),
                           ("longmemeval", "LongMemEval oracle"),
                           ("locomo", "LoCoMo-MC10")]:
        for model in MODELS_NEW:
            cells = []
            for arm in frozen.ARMS:
                group = [r for (d, _, m, a), r in rows.items() if (d, m, a) == (dataset, model, arm)]
                if dataset == "longmemeval":
                    cells.append(f"{mean(r['f1'] for r in group):.3f} F1 ({sum(r['exact'] for r in group)}/{len(group)} exact)")
                else:
                    cells.append(f"{sum(r['correct'] for r in group)}/{len(group)}")
            text.append("| " + " | ".join([label, model, *cells]) + " |")
    text += ["", "## Free-response completion and latency", "",
             "| Model | Nonempty finals /39 | At token limit | Median s | Mean s |",
             "|---|---:|---:|---:|---:|"]
    for model in MODELS_NEW:
        mine = [r for r in rows.values() if r["model"] == model]
        free = [r for r in mine if r["dataset"] != "locomo"]
        text.append(f"| {model} | {sum(bool(r['answer']) for r in free)}/{len(free)} | "
                    f"{sum(r['stop'] == 'length' for r in free)} | "
                    f"{median(r['seconds'] for r in mine):.1f} | {mean(r['seconds'] for r in mine):.1f} |")
    text += ["", "## Protocol and limits", "",
             "- Identical inputs, `reader_prompt()`, `score()`, arm order (seeded shuffle by case key), temperature 0, seed 42, num_ctx 4096 as `run.py`.",
             "- Documented deviation: free-text `num_predict` 96 -> 512 and `think=False` for thinking models, so the SCORED final answer (not reasoning) is measured — the exact qwen3:4b failure mode in RESULTS.md. LoCoMo keeps 96 + JSON letter enum, `think` unchanged from baseline semantics.",
             "- Same limits as RESULTS.md: small selected single-run samples; LoCoMo architecture arm benefits from curated annotations; shortest-option baseline 30/49.",
             "", "## Reproduce", "",
             "```sh", "python3 evaluation/local_readers/run_new_models.py",
             "python3 evaluation/local_readers/report_new_models.py", "```",
             "", "## Installed model digests", ""]
    for m in MODELS_NEW:
        digests = {r["digest"] for r in rows.values() if r["model"] == m}
        assert len(digests) == 1, (m, digests)
        text.append(f"- `{m}` — `{digests.pop()}`")
    text += ["", "Generation stop reasons: " + str(dict(Counter(r["stop"] for r in rows.values()))) + "."]
    (OUT / "RESULTS_NEW_MODELS.md").write_text("\n".join(text) + "\n", encoding="utf-8")
    print("\n".join(text[:14]))


if __name__ == "__main__":
    report()
