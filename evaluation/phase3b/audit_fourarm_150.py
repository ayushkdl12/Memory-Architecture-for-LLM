"""Phase 3B.2 Audit: Verify 150-case four-arm replay, leakage, and paired comparisons.

Preserves evaluation/synthetic/test_fourarm_results.jsonl as a development
evaluation (not an independent generalization result) and never modifies
historical evaluation/synthetic/test_results.jsonl.
"""
from __future__ import annotations

import argparse
import json
import math
import re
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CASES_PATH = ROOT / "evaluation" / "synthetic" / "test_cases.json"
ARCHIVE_PATH = ROOT / "evaluation" / "synthetic" / "test_results.jsonl"
FOURARM_PATH = ROOT / "evaluation" / "synthetic" / "test_fourarm_results.jsonl"
DEFAULT_OUT = ROOT / "evaluation" / "phase3b" / "runs" / "fourarm_150_audit.json"


def normalized(text: str) -> str:
    return " ".join(re.findall(r"\w+", (text or "").casefold()))


def verify_quote_lines(body: list[str], active_atoms: list[dict],
                       turn_texts: list[str]) -> list[dict]:
    """Check each memory_quotes line against ITS OWN atom, not the quote pool.

    A line is ``{atom text} [source: {atom source_quote}]``. The atoms are
    identified by the value embedded in the line, and the quote must belong to
    one of THOSE atoms: a swapped quote from another active atom fails even
    though it exists somewhere in the context. The quote must also appear
    verbatim in the source conversation, and "source quote unavailable" is
    only accepted when the atom truly has no quote.
    """
    norm_turns = [normalized(t) for t in turn_texts]
    mismatches = []
    for line in body:
        if " [source: " not in line or not line.endswith("]"):
            mismatches.append({"reason": "malformed_quote_line", "line": line})
            continue
        atom_part, quote_part = line.rsplit(" [source: ", 1)
        quote_text = quote_part[:-1]
        atom_norm = normalized(atom_part)
        matches = [
            a for a in active_atoms
            if normalized(a.get("value")) and normalized(a.get("value")) in atom_norm
        ]
        if not matches:
            mismatches.append({"reason": "atom_part_not_in_active_values",
                               "atom_part": atom_part})
            continue
        own_quotes = {a.get("quote") for a in matches if a.get("quote")}
        if quote_text == "source quote unavailable":
            if own_quotes:
                mismatches.append({"reason": "missing_quote_although_available",
                                   "atom_part": atom_part})
            continue
        if quote_text not in own_quotes:
            mismatches.append({"reason": "quote_not_from_this_atom",
                               "atom_part": atom_part, "quote": quote_text})
            continue
        if not any(normalized(quote_text) in turn for turn in norm_turns):
            mismatches.append({"reason": "quote_not_in_source_turns",
                               "quote": quote_text})
    return mismatches


def exact_mcnemar_p(b: int, c: int) -> float:
    n = b + c
    if n == 0:
        return 1.0
    k = min(b, c)
    tail = sum(math.comb(n, i) for i in range(k + 1)) / (2 ** n)
    return min(1.0, 2.0 * tail)


def audit() -> dict:
    cases = json.loads(CASES_PATH.read_text())
    case_by_id = {c["id"]: c for c in cases}
    archive_by_id = {r["id"]: r for r in (json.loads(l) for l in ARCHIVE_PATH.read_text().splitlines() if l.strip())}
    fourarm_rows = [json.loads(l) for l in FOURARM_PATH.read_text().splitlines() if l.strip()]
    fourarm_by_id = {r["id"]: r for r in fourarm_rows}

    if len(fourarm_rows) != 150 or set(fourarm_by_id) != set(case_by_id):
        raise ValueError(f"Expected 150 unique IDs, got {len(fourarm_rows)} rows / {len(fourarm_by_id)} unique")

    # 1-3. Context, quote, and leakage inspection across all 150 cases
    stateless_nonempty = []
    quote_mismatches = []
    stale_in_memory_ctx = []
    stale_in_quotes_ctx = []
    expected_without_turn_support = []
    unexpected_tokens_in_prompt = []

    for cid in sorted(case_by_id):
        case = case_by_id[cid]
        row = fourarm_by_id[cid]
        ctxs = row["evidence"]["contexts"]
        atoms = row["evidence"]["atoms"]
        active_atoms = [a for a in atoms if a["active"]]

        # Stateless must be empty
        if ctxs["stateless"] != "":
            stateless_nonempty.append(cid)

        # Verify memory_quotes lines contain only active atom content + its own source quote
        mq = ctxs["memory_quotes"]
        if mq:
            lines = mq.splitlines()
            if lines[0] != "<memory context>" or lines[-1] != "</memory context>":
                quote_mismatches.append({"id": cid, "reason": "missing_delimiters"})
            else:
                for mismatch in verify_quote_lines(lines[1:-1], active_atoms, case["turns"]):
                    quote_mismatches.append({"id": cid, **mismatch})

        # Check stale leakage in structured contexts
        stale = case.get("stale")
        if stale:
            ns = normalized(stale)
            if ns in normalized(ctxs["memory"]):
                stale_in_memory_ctx.append(cid)
            if ns in normalized(ctxs["memory_quotes"]):
                stale_in_quotes_ctx.append(cid)

        # Check no label/group metadata leaked into any context
        all_turns_norm = normalized(" ".join(case["turns"]))
        for arm_name, ctx_text in ctxs.items():
            for forbidden in ("expected:", "stale:", "group:"):
                if forbidden in ctx_text.lower():
                    unexpected_tokens_in_prompt.append({"id": cid, "arm": arm_name, "token": forbidden})
            if arm_name in ("memory", "memory_quotes") and normalized(case["expected"]) in normalized(ctx_text):
                if normalized(case["expected"]) not in all_turns_norm:
                    expected_without_turn_support.append({"id": cid, "arm": arm_name})

    # 4. Recompute scores, paired wins/losses, and failure categories
    arms = ("stateless", "vector", "memory", "memory_quotes")
    scores = {}
    by_group = defaultdict(dict)
    for arm in arms:
        scores[arm] = sum(1 for cid in case_by_id if fourarm_by_id[cid]["correct"][arm])
        for grp in ("update", "recall", "clutter"):
            gids = [c["id"] for c in cases if c["group"] == grp]
            by_group[grp][arm] = sum(1 for cid in gids if fourarm_by_id[cid]["correct"][arm])

    def paired_stats(left: dict[int, bool], right: dict[int, bool]) -> dict:
        wins = [cid for cid in sorted(case_by_id) if not left[cid] and right[cid]]
        losses = [cid for cid in sorted(case_by_id) if left[cid] and not right[cid]]
        ties_ok = sum(1 for cid in case_by_id if left[cid] and right[cid])
        ties_fail = sum(1 for cid in case_by_id if not left[cid] and not right[cid])
        return {
            "wins": len(wins),
            "losses": len(losses),
            "ties_correct": ties_ok,
            "ties_incorrect": ties_fail,
            "win_ids": wins,
            "loss_ids": losses,
            "exact_mcnemar_p": round(exact_mcnemar_p(len(wins), len(losses)), 6),
        }

    paired = {
        "memory_vs_vector": paired_stats(
            {cid: fourarm_by_id[cid]["correct"]["vector"] for cid in case_by_id},
            {cid: fourarm_by_id[cid]["correct"]["memory"] for cid in case_by_id},
        ),
        "memory_quotes_vs_vector": paired_stats(
            {cid: fourarm_by_id[cid]["correct"]["vector"] for cid in case_by_id},
            {cid: fourarm_by_id[cid]["correct"]["memory_quotes"] for cid in case_by_id},
        ),
        "memory_quotes_vs_memory": paired_stats(
            {cid: fourarm_by_id[cid]["correct"]["memory"] for cid in case_by_id},
            {cid: fourarm_by_id[cid]["correct"]["memory_quotes"] for cid in case_by_id},
        ),
        "current_memory_vs_archived_memory": paired_stats(
            {cid: archive_by_id[cid]["correct"]["memory"] for cid in case_by_id},
            {cid: fourarm_by_id[cid]["correct"]["memory"] for cid in case_by_id},
        ),
    }

    # Failure taxonomy for memory and memory_quotes
    failure_taxonomy = {}
    for arm in ("memory", "memory_quotes"):
        cats = Counter()
        examples = defaultdict(list)
        for cid in sorted(case_by_id):
            row = fourarm_by_id[cid]
            if row["correct"][arm]:
                continue
            if not row["stored"]:
                stage = "extraction_or_storage"
            elif not row["injected"] and arm == "memory":
                stage = "retrieval_or_packing"
            elif case_by_id[cid].get("stale") and normalized(case_by_id[cid]["stale"]) in normalized(row["answers"][arm]):
                stage = "reader_or_stale_leak"
            else:
                stage = "reader_generation"
            cats[stage] += 1
            if len(examples[stage]) < 5:
                examples[stage].append({
                    "id": cid,
                    "group": row["group"],
                    "expected": case_by_id[cid]["expected"],
                    "answer": row["answers"][arm],
                })
        failure_taxonomy[arm] = {"counts": dict(cats), "examples": dict(examples)}

    return {
        "evaluation_status": "development_evaluation_only",
        "generalization_note": (
            "Preserved as a development evaluation on the 150 templated synthetic cases "
            "(5 templates x 3 groups). It does NOT establish independent generalization."
        ),
        "n_cases": len(fourarm_rows),
        "leakage_and_integrity_checks": {
            "stateless_nonempty_count": len(stateless_nonempty),
            "quote_mismatches_count": len(quote_mismatches),
            "quote_mismatches": quote_mismatches[:10],
            "stale_in_memory_ctx_count": len(stale_in_memory_ctx),
            "stale_in_quotes_ctx_count": len(stale_in_quotes_ctx),
            "expected_without_turn_support_count": len(expected_without_turn_support),
            "unexpected_tokens_in_prompt_count": len(unexpected_tokens_in_prompt),
        },
        "scores_out_of_150": scores,
        "archived_scores_out_of_150": {
            arm: sum(1 for cid in case_by_id if archive_by_id[cid]["correct"][arm])
            for arm in ("stateless", "vector", "memory")
        },
        "by_group_out_of_50": dict(by_group),
        "paired_comparisons": paired,
        "failure_taxonomy": failure_taxonomy,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Audit 150-case four-arm replay.")
    parser.add_argument("--output", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args()
    report = audit()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + "\n")
    print("Scores /150:", report["scores_out_of_150"])
    print("By group /50:", report["by_group_out_of_50"])
    print("Leakage checks:", json.dumps(report["leakage_and_integrity_checks"], indent=2))
    print("Paired:", json.dumps({
        k: {kk: vv for kk, vv in v.items() if kk not in ("win_ids", "loss_ids")}
        for k, v in report["paired_comparisons"].items()
    }, indent=2))
    print("Failures:", json.dumps(report["failure_taxonomy"], indent=2))


if __name__ == "__main__":
    main()
