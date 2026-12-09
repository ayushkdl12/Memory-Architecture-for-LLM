"""Validate the full paired prediction grid and produce the reader comparison."""
import json
from collections import Counter
from statistics import mean
from run import ARMS, MODELS, OUT, ROOT, cases, score


def report():
    fixtures = {(dataset, key):(question, contexts, ref, stale)
                for dataset, key, question, contexts, ref, stale in cases()}
    expected = {(d, k, model, arm) for d, k in fixtures for model in MODELS for arm in ARMS}
    rows = {}
    for line in (OUT/"predictions.jsonl").read_text().splitlines():
        row = json.loads(line)
        key = (row["dataset"], row["case"], row["model"], row["arm"])
        if key in rows:
            raise ValueError(f"Duplicate: {key}")
        question, contexts, ref, stale = fixtures[key[:2]]
        assert row["context"] == contexts[key[-1]] and row["reference"] == ref and row["question"] == question
        assert all(row[k] == v for k, v in score(key[0], row["answer"], ref, stale).items())
        rows[key] = row
    if set(rows) != expected:
        raise ValueError(f"Missing {len(expected-set(rows))} matched responses")
    text = ["# Local answer-model comparison", "",
            f"{len(rows)} new local generations using the same stored context per question and memory condition across readers.",
            "", "| Benchmark | Model | No memory | Vector | Architecture |",
            "|---|---|---:|---:|---:|"]
    for dataset, label in [("correction","Corrected facts"),("longmemeval","LongMemEval oracle"),("locomo","LoCoMo-MC10")]:
        for model in MODELS:
            cells = []
            for arm in ARMS:
                group = [r for (d, _, m, a), r in rows.items() if (d,m,a)==(dataset,model,arm)]
                if dataset == "longmemeval":
                    cells.append(f"{mean(r['f1'] for r in group):.3f} F1 ({sum(r['exact'] for r in group)}/{len(group)} exact)")
                else:
                    cells.append(f"{sum(r['correct'] for r in group)}/{len(group)}")
            text.append("| "+" | ".join([label,model,*cells])+" |")
    text += ["", "## Free-response completion", "",
             "| Model | Nonempty finals out of 39 | Responses at token limit |",
             "|---|---:|---:|"]
    for model in MODELS:
        free = [r for r in rows.values() if r["model"] == model and r["dataset"] != "locomo"]
        text.append(f"| {model} | {sum(bool(r['answer']) for r in free)}/{len(free)} | {sum(r['stop']=='length' for r in free)} |")
    sampled = {k for d, k in fixtures if d == "locomo"}
    original = json.loads((ROOT/"frontend/public/locomo-comparison.json").read_text())
    selected = [q for q in original["questions"] if q["id"] in sampled]
    shortest = sum(min(range(len(q["choices"])), key=lambda i: len(q["choices"][i].strip())) == q["gold"]
                   for q in selected)
    text += ["", "## Protocol and limits", "",
             f"- On these same LoCoMo examples, choosing the shortest option without reading the question gets {shortest}/{len(selected)} correct.",
             "- **Corrected facts** uses six scripted updates. A correct reply contains the current value and omits the old value.",
             "- **LongMemEval** uses the seven saved oracle evidence-session cases. Scores are mean per-question lexical token F1 and exact match. The saved questions omit the original question date. All readers received the same undated question. These scores use a different prompt from the original pilot.",
             "- **LoCoMo** uses one deterministically sampled question per available conversation and category. Vector contexts use archived top-turn rankings. Architecture contexts use the current retrieval code on supplied observations and events. This grants the architecture access to curated annotations. The answer choices can also reveal the correct option.",
             "- Each arm received up to 768 UTF-8 bytes of memory. No-memory received an empty context. The reader was changed independently of extraction, embedding and ranking. Generation used temperature 0, seed 42, a 4096-token context and up to 96 output tokens. Qwen3 free-response generation shared the 96 tokens between reasoning and the final answer. Only its final-answer field was scored. Empty finals count as misses. Thinking was disabled for constrained letter choices. LoCoMo enforced a JSON letter choice.",
             "- Samples are small, selected and single-run. Lexical F1 can miss paraphrases, abstentions and preferences. These results support comparisons within this run.",
             "", "## Reproduce", "", "With local Ollama running and the listed models installed, execute these from the repository root. The runner reuses completed predictions with matching fingerprints. For a fresh experiment, run in a clean copy with no predictions file.", "",
             "```sh", "python3 evaluation/local_readers/run.py", "python3 evaluation/local_readers/report.py", "```",
             "", "## Installed model digests", ""]
    for m in MODELS:
        digests = {r["digest"] for r in rows.values() if r["model"]==m}
        assert len(digests)==1
        text.append(f"- `{m}` — `{digests.pop()}`")
    text += ["", "Generation stop reasons: "+str(dict(Counter(r["stop"] for r in rows.values())))+"."]
    diagnostic = OUT/"qwen_budget.json"
    if diagnostic.exists():
        text += ["", "## Qwen3 budget check", "",
                 "A separate one-case diagnostic reran the first correction case with 1,024 generated tokens. These three generations are excluded from the main scores.", "",
                 "| Condition | Returned a final answer | Correct current value | Generated tokens |",
                 "|---|---:|---:|---:|"]
        for r in json.loads(diagnostic.read_text()):
            text.append(f"| {r['arm']} | {bool(r['answer'])} | {r['correct']} | {r['generated_tokens']} |")
    (OUT/"RESULTS.md").write_text("\n".join(text)+"\n")
    fields = ("dataset", "case", "arm", "model", "question", "reference", "context", "answer", "correct", "f1")
    public_rows = [{k:r[k] for k in fields if k in r} for r in rows.values()]
    (ROOT/"frontend/public/local-reader-results.json").write_text(json.dumps(public_rows, ensure_ascii=False))
    print("\n".join(text[:15]))


if __name__ == "__main__":
    report()
