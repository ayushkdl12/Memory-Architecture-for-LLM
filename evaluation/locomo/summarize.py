"""Summarize the local dialogue-turn baseline after all questions finish."""
import json
import re
from pathlib import Path
from statistics import mean

OUT = Path(__file__).resolve().parent
rows = [json.loads(line) for line in (OUT / "predictions.jsonl").read_text().splitlines()]
raw = json.loads((OUT.parents[1] / "data/locomo10.json").read_text())
expected = {f"{s['sample_id']}_q{i}" for s in raw for i in range(len(s["qa"]))}
assert len(rows) == len(expected) and {r["id"] for r in rows} == expected
valid = {s["sample_id"]: {t["dia_id"] for v in s["conversation"].values()
                           if isinstance(v,list) for t in v} for s in raw}
for r in rows:
    conv = r["id"].split("_")[0]
    refs = set()
    for label in r["evidence"]:
        for session, turn in re.findall(r"D:?(\d+):(\d+)", label):
            refs.add(f"D{int(session)}:{int(turn)}")
    refs &= valid[conv]
    if refs:
        ranks = [n for n, doc in enumerate(r["retrieved"], 1) if doc in refs]
        r["recall"] = len(ranks)/len(refs)
        r["hit"] = int(bool(ranks))
        r["rr"] = 1/min(ranks) if ranks else 0

lines = ["# LoCoMo-MC10 dialogue retrieval baseline", "",
         "| Official type | Questions | Correct | Accuracy | Evidence-scored | Recall@8 | Hit@8 | MRR@8 |",
         "|---|---:|---:|---:|---:|---:|---:|---:|"]
for group in ["Overall"] + sorted({r["type"] for r in rows}):
    subset = [r for r in rows if group == "Overall" or r["type"] == group]
    correct = sum(r["prediction"] == r["gold"] for r in subset)
    scored = [r for r in subset if "hit" in r]
    lines.append(f"| {group} | {len(subset)} | {correct} | {correct/len(subset):.1%} | {len(scored)} | "
                 + " | ".join(f'{mean(r[k] for r in scored):.3f}' for k in ["recall","hit","rr"])+" |")
lines.extend(["", "All ten conversations were scored independently. Retrieval used cosine similarity over dated dialogue turns with speaker names and text, using Ollama all-minilm. Llama 3.2 3B saw eight turns and the ten original choices. Temperature was zero, seed 42, and decoding was constrained to one choice. The evaluation used the official question_type labels. Image pixels and image captions were omitted.",
              "", "Answer accuracy uses every question. Retrieval metrics are per-question macro averages over questions with at least one resolvable annotated turn. Compound and zero-padded IDs were normalized. Recall measures the fraction of annotated turns found, hit measures whether any appeared, and reciprocal rank uses the first matching turn. All retrieval metrics are truncated at eight. Adversarial annotations may identify related turns without supporting an answer.",
              "", "This is a raw-turn semantic baseline. The experiment bypasses PostgreSQL, memory extraction, temporal updates, retention, and the application prompt builder. It establishes a comparison point for the full agent.",
              "", "Reproduce from the repository root with a running Ollama server and the two installed models. Download the [official transformed JSONL](https://huggingface.co/datasets/Percena/locomo-mc10/blob/7d59a04/transformed/locomo_mc10_with_name.json). The runner resumes completed question IDs from predictions.jsonl. Use an empty output directory copy of the scripts at the same project depth for a fresh run.",
              "", "```sh", "backend/.venv/bin/python evaluation/locomo/run.py /path/to/locomo_mc10_with_name.json",
              "python3 evaluation/locomo/summarize.py", "```"])

snapshot_path = OUT / "snapshot_predictions.jsonl"
if snapshot_path.exists():
    snapshot = [json.loads(line) for line in snapshot_path.read_text().splitlines()]
    comparison = {r["id"]: r for r in rows if r["id"].startswith("conv-26_")}
    assert len(snapshot) == len(comparison) and {r["id"] for r in snapshot} == comparison.keys()
    lines.extend(["", "## Stored-memory snapshot on conversation 26", "",
                  "The read-only database snapshot contained 209 atoms in 19 sessions. One was active, 206 were archived and two were inactive with ACTIVE retention status. This run embeds the single eligible atom afresh, applies the configured 0.12 threshold and uses the project's memory-context builder. It isolates this conversation and omits web search. The original ingestion mode is unverified. This is a post-retention snapshot evaluation, not an ingestion replay or an ablation of retention alone.",
                  "", "| Official type | Questions | With memory | Snapshot correct | Snapshot accuracy | Raw-turn correct | Raw-turn accuracy |",
                  "|---|---:|---:|---:|---:|---:|---:|"])
    for group in ["Overall"] + sorted({r["type"] for r in snapshot}):
        subset = [r for r in snapshot if group == "Overall" or r["type"] == group]
        matched = [comparison[r["id"]] for r in subset]
        n = len(subset)
        a = sum(r["gold"] == r["prediction"] for r in subset)
        b = sum(r["gold"] == r["prediction"] for r in matched)
        lines.append(f"| {group} | {n} | {sum(bool(r['selected']) for r in subset)} | {a} | {a/n:.1%} | {b} | {b/n:.1%} |")
    lines.extend(["", "Turn-level retrieval labels are available for raw dialogue. The stored atoms lack verified turn-level provenance, so the raw-turn retrieval metrics must not be attributed to the snapshot."])

non_adv = [r for r in rows if r["type"] != "adversarial"]
correct = sum(r["gold"] == r["prediction"] for r in non_adv)
lines.extend(["", "## Interpretation",
              "", f"Across the {len(non_adv)} non-adversarial questions, {correct} were correct ({correct/len(non_adv):.1%}). All 446 adversarial questions have the keyed answer ‘Not answerable’. A correct adversarial choice therefore does not demonstrate recall of a specific fact.",
              "", "The transformed question-type labels are reproduced verbatim. For example, the publisher labels conv-26_q0 (a date question) multi_hop. Interpret the by-type table using this dataset-specific convention.",
              "", "Input SHA-256 fingerprints",
              "", "- Official transformed JSONL at revision 7d59a04 — f40bfcae483766c92418a0ad436315c07a9cf9d709a0b1858451583b88acd126",
              "- Local raw conversations — 79fa87e90f04081343b8c8debecb80a9a6842b76a7aa537dc9fdf651ea698ff4"])

for hit, description in [(1, "at least one annotated turn appeared"), (0, "no annotated turn appeared")]:
    subset = [r for r in non_adv if r.get("hit") == hit]
    correct = sum(r["prediction"] == r["gold"] for r in subset)
    if subset:
        lines.append(f"\nAmong non-adversarial questions with scorable evidence where {description} in the top eight, the model answered {correct}/{len(subset)} correctly ({correct/len(subset):.1%}).")
(OUT/"RESULTS.md").write_text("\n".join(lines)+"\n")
