"""Phase 4.1: Offline LoCoMo-MC10 reconciliation and retrieval metric verification.

Joins closed_book_predictions.jsonl, predictions.jsonl, replay_predictions.jsonl,
and data/locomo10.json strictly by question ID, checking for duplicates, missing
IDs, gold mismatches, before/after retention transitions, and computing macro
Recall@8, Hit@8, and MRR@8 over resolvable gold evidence.
"""
from __future__ import annotations

import argparse
import ast
import json
import re
from collections import Counter, defaultdict
from pathlib import Path
from statistics import mean

ROOT = Path(__file__).resolve().parents[2]
LOCOMO_DIR = ROOT / "evaluation" / "locomo"
DATA_PATH = ROOT / "data" / "locomo10.json"


def normalize_evidence(value) -> list[str]:
    if value is None:
        return []
    if isinstance(value, (list, tuple, set)):
        out = []
        for item in value:
            out.extend(normalize_evidence(item))
        return out
    text = str(value).strip()
    if not text:
        return []
    if text.startswith("[") and text.endswith("]"):
        try:
            return normalize_evidence(ast.literal_eval(text))
        except (ValueError, SyntaxError):
            pass
    return [part.strip() for part in text.replace(",", ";").split(";") if part.strip()]


def parse_turn_ids(items: list[str], valid_turns: set[str]) -> list[str]:
    seen = set()
    ordered = []
    for raw in items:
        for session, turn in re.findall(r"D:?(\d+):(\d+)", str(raw)):
            tid = f"D{int(session)}:{int(turn)}"
            if tid in valid_turns and tid not in seen:
                seen.add(tid)
                ordered.append(tid)
    return ordered


def load_jsonl_unique(path: Path, *, phase_filter: str | None = None) -> tuple[dict[str, dict], int]:
    rows = {}
    dups = 0
    for line in path.read_text().splitlines():
        if not line.strip():
            continue
        r = json.loads(line)
        if phase_filter is not None and r.get("phase") != phase_filter:
            continue
        qid = r["id"]
        if qid in rows:
            dups += 1
        rows[qid] = r
    return rows, dups


def retrieval_metrics(gold_set: set[str], candidate_turn_sets: list[list[str]]) -> dict | None:
    if not gold_set:
        return None
    top8 = candidate_turn_sets[:8]
    union_r = set()
    first_hit_rank = None
    for rank, turn_list in enumerate(top8, start=1):
        tset = set(turn_list)
        union_r |= tset
        if first_hit_rank is None and (gold_set & tset):
            first_hit_rank = rank
    recall = len(gold_set & union_r) / len(gold_set)
    hit = 1.0 if (gold_set & union_r) else 0.0
    mrr = (1.0 / first_hit_rank) if first_hit_rank is not None else 0.0
    return {"recall": recall, "hit": hit, "mrr": mrr}


def reconcile() -> dict:
    raw_data = json.loads(DATA_PATH.read_text())
    valid_turns_by_conv = {}
    expected_qids = set()
    for sample in raw_data:
        cid = sample["sample_id"]
        valid_turns_by_conv[cid] = {
            t["dia_id"]
            for v in sample["conversation"].values()
            if isinstance(v, list)
            for t in v
        }
        for i in range(len(sample["qa"])):
            expected_qids.add(f"{cid}_q{i}")

    closed_book, cb_dups = load_jsonl_unique(LOCOMO_DIR / "closed_book_predictions.jsonl")
    raw_turns, rt_dups = load_jsonl_unique(LOCOMO_DIR / "predictions.jsonl")
    before, bef_dups = load_jsonl_unique(LOCOMO_DIR / "replay_predictions.jsonl", phase_filter="before")
    after, aft_dups = load_jsonl_unique(LOCOMO_DIR / "replay_predictions.jsonl", phase_filter="after")

    integrity = {
        "expected_questions": len(expected_qids),
        "conversations": len(valid_turns_by_conv),
        "counts": {
            "closed_book": len(closed_book),
            "raw_turns": len(raw_turns),
            "before": len(before),
            "after": len(after),
        },
        "duplicates": {
            "closed_book": cb_dups,
            "raw_turns": rt_dups,
            "before": bef_dups,
            "after": aft_dups,
        },
        "missing_ids": {
            "closed_book": sorted(expected_qids - set(closed_book)),
            "raw_turns": sorted(expected_qids - set(raw_turns)),
            "before": sorted(expected_qids - set(before)),
            "after": sorted(expected_qids - set(after)),
        },
    }

    arms = {"closed_book": closed_book, "raw_turns": raw_turns, "before": before, "after": after}
    gold_by_id = {qid: raw_turns[qid]["gold"] for qid in expected_qids}
    overall_correct = {
        name: sum(1 for qid in expected_qids if rows[qid]["prediction"] == gold_by_id[qid])
        for name, rows in arms.items()
    }

    # Check gold consistency across files that store 'gold'
    gold_mismatches = 0
    for qid in expected_qids:
        golds = {arms[name][qid]["gold"] for name in ("raw_turns", "before", "after")}
        if len(golds) != 1:
            gold_mismatches += 1
    integrity["gold_mismatches"] = gold_mismatches

    # By official question type
    qtypes = sorted({raw_turns[qid]["type"] for qid in expected_qids})
    by_type = {}
    for qt in qtypes:
        qids = [qid for qid in expected_qids if raw_turns[qid]["type"] == qt]
        by_type[qt] = {
            "n": len(qids),
            **{
                name: {
                    "correct": sum(1 for qid in qids if rows[qid]["prediction"] == gold_by_id[qid]),
                    "accuracy": round(sum(1 for qid in qids if rows[qid]["prediction"] == gold_by_id[qid]) / len(qids), 4),
                }
                for name, rows in arms.items()
            },
        }

    # Conversation-level summaries
    by_conv = {}
    for cid in sorted(valid_turns_by_conv):
        qids = [qid for qid in expected_qids if qid.startswith(f"{cid}_")]
        by_conv[cid] = {
            "n": len(qids),
            **{
                name: {
                    "correct": sum(1 for qid in qids if rows[qid]["prediction"] == gold_by_id[qid]),
                    "accuracy": round(sum(1 for qid in qids if rows[qid]["prediction"] == gold_by_id[qid]) / len(qids), 4),
                }
                for name, rows in arms.items()
            },
        }

    # Before/after retention transitions
    transitions = Counter()
    for qid in expected_qids:
        b_ok = before[qid]["prediction"] == before[qid]["gold"]
        a_ok = after[qid]["prediction"] == after[qid]["gold"]
        transitions[(b_ok, a_ok)] += 1

    # Retrieval metrics: Recall@8, Hit@8, MRR@8
    ret_summary = {}
    for name in ("raw_turns", "before", "after"):
        scores = []
        missing_gold = 0
        unmapped_candidates = 0
        total_candidates = 0
        for qid in expected_qids:
            conv = qid.split("_")[0]
            valid = valid_turns_by_conv[conv]
            gold_set = set(parse_turn_ids(normalize_evidence(raw_turns[qid].get("evidence", [])), valid))
            if not gold_set:
                missing_gold += 1
                continue
            if name == "raw_turns":
                cands = [parse_turn_ids([tid], valid) for tid in raw_turns[qid].get("retrieved", [])]
            else:
                ev_lists = arms[name][qid].get("evidence_by_atom", [])
                cands = []
                for ev in ev_lists:
                    total_candidates += 1
                    parsed = parse_turn_ids(normalize_evidence(ev), valid)
                    if not parsed:
                        unmapped_candidates += 1
                    cands.append(parsed)
            m = retrieval_metrics(gold_set, cands)
            if m:
                scores.append(m)

        ret_summary[name] = {
            "resolvable_questions": len(scores),
            "missing_or_unresolvable_gold": missing_gold,
            "macro_recall_at_8": round(mean(s["recall"] for s in scores), 4) if scores else 0.0,
            "macro_hit_at_8": round(mean(s["hit"] for s in scores), 4) if scores else 0.0,
            "macro_mrr_at_8": round(mean(s["mrr"] for s in scores), 4) if scores else 0.0,
            "total_atom_candidates": total_candidates,
            "unmapped_atom_candidates": unmapped_candidates,
        }

    return {
        "benchmark": "LoCoMo-MC10",
        "ingestion_note": (
            "Structured replay ('before'/'after') ingested supplied gold observations and event summaries; "
            "it does not establish live dialogue LLM extraction accuracy."
        ),
        "integrity": integrity,
        "overall_correct": overall_correct,
        "overall_accuracy": {k: round(v / len(expected_qids), 4) for k, v in overall_correct.items()},
        "by_type": by_type,
        "by_conversation": by_conv,
        "retention_transitions": {
            "kept_correct": transitions[(True, True)],
            "kept_incorrect": transitions[(False, False)],
            "lost_after_retention": transitions[(True, False)],
            "gained_after_retention": transitions[(False, True)],
        },
        "retrieval_at_8": ret_summary,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Reconcile LoCoMo-MC10 predictions and retrieval metrics.")
    parser.add_argument("--output", type=Path, default=ROOT / "evaluation" / "phase4" / "locomo_reconciliation.json")
    args = parser.parse_args()

    report = reconcile()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + "\n")
    print("Overall correct:", report["overall_correct"])
    print("Transitions:", report["retention_transitions"])
    print("Retrieval@8:", json.dumps(report["retrieval_at_8"], indent=2))


if __name__ == "__main__":
    main()
