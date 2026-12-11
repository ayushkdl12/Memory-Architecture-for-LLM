"""Export verified public aggregate metrics from Phases 3A–6 for the evaluation dashboard.

Reads only verified source artifacts and omits private blind keys, reviewer
notes, and private holdout inputs.
"""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DEST = ROOT / "frontend" / "public" / "phase3b-to-6-summary.json"


def build_summary() -> dict:
    fourarm = json.loads((ROOT / "evaluation/phase3b/runs/fourarm_150_audit.json").read_text())
    ablations = json.loads((ROOT / "evaluation/phase3b/runs/ablations.json").read_text())
    scale = json.loads((ROOT / "evaluation/phase3b/runs/scale_benchmark.json").read_text())
    locomo = json.loads((ROOT / "evaluation/phase4/locomo_reconciliation.json").read_text())
    longmem = json.loads((ROOT / "evaluation/phase4/longmemeval_verification.json").read_text())

    phase3a_rows = [
        json.loads(l)
        for l in (ROOT / "evaluation/phase3/final_results.jsonl").read_text().splitlines()
        if l.strip()
    ]
    phase3a_scores = {
        arm: sum(1 for r in phase3a_rows if r["correct"][arm])
        for arm in ("stateless", "vector", "memory", "memory_quotes")
    }

    return {
        "generated_from": [
            "evaluation/phase3/final_results.jsonl",
            "evaluation/phase3b/runs/fourarm_150_audit.json",
            "evaluation/phase3b/runs/ablations.json",
            "evaluation/phase3b/runs/scale_benchmark.json",
            "evaluation/phase4/locomo_reconciliation.json",
            "evaluation/phase4/longmemeval_verification.json",
        ],
        "phase3a_development": {
            "n_cases": len(phase3a_rows),
            "model": "llama3.2:3b",
            "scores": phase3a_scores,
            "note": "Development replay on 30 inspected fixture cases (5 categories x 6).",
        },
        "phase3b_150_development": {
            "evaluation_status": fourarm["evaluation_status"],
            "generalization_note": fourarm["generalization_note"],
            "n_cases": fourarm["n_cases"],
            "scores_out_of_150": fourarm["scores_out_of_150"],
            "archived_scores_out_of_150": fourarm["archived_scores_out_of_150"],
            "by_group_out_of_50": fourarm["by_group_out_of_50"],
            "leakage_and_integrity_checks": fourarm["leakage_and_integrity_checks"],
            "paired_comparisons": {
                k: {kk: vv for kk, vv in v.items() if kk not in ("win_ids", "loss_ids")}
                for k, v in fourarm["paired_comparisons"].items()
            },
            "failure_taxonomy": fourarm["failure_taxonomy"],
        },
        "ablations": {
            "ordering": {k: v for k, v in ablations["ordering_ablation"].items() if k != "cases"},
            "retention": {k: v for k, v in ablations["retention_ablation"].items() if k != "cases"},
            "active_version_filtering": ablations["active_version_filtering_archive"],
        },
        "scale_benchmark": {
            "hardware": scale["hardware"],
            "backend": scale["backend"],
            "chat_model": scale["chat_model"],
            "embed_model": scale["embed_model"],
            "extraction_latency_ms": scale["extraction_latency_ms"],
            "retrieval_scale": scale["retrieval_scale"],
        },
        "locomo_reconciliation": {
            "expected_questions": locomo["integrity"]["expected_questions"],
            "ingestion_note": locomo["ingestion_note"],
            "overall_correct": locomo["overall_correct"],
            "overall_accuracy": locomo["overall_accuracy"],
            "retention_transitions": locomo["retention_transitions"],
            "retrieval_at_8": locomo["retrieval_at_8"],
        },
        "longmemeval_and_readers": longmem,
        "pending_studies": [
            {
                "name": "Phase 3B Independent 30-Conversation Evaluation",
                "status": "pending_independent_author_dataset",
                "runner": "evaluation/phase3b/four_arm_runner.py",
            },
            {
                "name": "Phase 5 Blinded Reply Review (72-reply & 120-reply)",
                "status": "materials_ready_human_study_pending",
                "script": "evaluation/controlled/report.py",
            },
            {
                "name": "Phase 5 Developer Inspector Pilot (3–5 developers)",
                "status": "materials_ready_human_study_pending",
                "protocol": "evaluation/phase5/STUDY_PROTOCOL.md",
            },
        ],
    }


def main() -> None:
    DEST.parent.mkdir(parents=True, exist_ok=True)
    summary = build_summary()
    DEST.write_text(json.dumps(summary, indent=2) + "\n")
    print("Wrote", DEST)


if __name__ == "__main__":
    main()
