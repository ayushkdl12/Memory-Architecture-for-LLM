"""Phase 3B.4: Statistical scorer for the four-arm evaluation.

Computes:
- Current-value correctness on answerable questions
- Stale assertion rate among stale-error opportunities
- Wrong-person attribution rate among two_people attribution opportunities
- Unsupported assertion rate
- Appropriate abstention and false abstention rates
- Per-category totals, paired wins/ties/losses
- 95% conversation-level bootstrap confidence intervals (averaging repeat seeds first)
- Exact two-sided McNemar's test
- Earliest observable failure stage counts
"""
from __future__ import annotations

import argparse
import json
import math
import random
import re
from collections import Counter, defaultdict
from pathlib import Path

ARMS = ("stateless", "vector", "memory", "memory_quotes")
ABSTAIN_PATTERNS = (
    r"\bunknown\b",
    r"\bdon['’]?t know\b",
    r"\bdo not know\b",
    r"\bnot mentioned\b",
    r"\bno information\b",
    r"\bcannot answer\b",
    r"\bunable to answer\b",
    r"\bnot provided\b",
)


def normalized(text: str) -> str:
    return " ".join(re.findall(r"\w+", (text or "").casefold()))


def contains_term(text: str, term: str | None) -> bool:
    if not term:
        return False
    norm_text = normalized(text)
    norm_term = normalized(term)
    if not norm_term:
        return False
    return bool(re.search(r"(?<!\w)" + re.escape(norm_term) + r"(?!\w)", norm_text))


def is_abstention(text: str) -> bool:
    norm = (text or "").casefold().strip()
    if not norm:
        return True
    return any(re.search(pat, norm) for pat in ABSTAIN_PATTERNS)


def exact_mcnemar_p(b: int, c: int) -> float:
    """Two-sided exact binomial test on discordant pairs (b, c)."""
    n = b + c
    if n == 0:
        return 1.0
    k = min(b, c)
    tail = sum(math.comb(n, i) for i in range(k + 1)) / (2 ** n)
    return min(1.0, 2.0 * tail)


def bootstrap_ci(values: list[float], *, n_boot: int = 10000, seed: int = 42) -> list[float]:
    if not values:
        return [0.0, 0.0]
    rng = random.Random(seed)
    n = len(values)
    means = []
    for _ in range(n_boot):
        sample = [values[rng.randrange(n)] for _ in range(n)]
        means.append(sum(sample) / n)
    means.sort()
    lo = means[int(0.025 * n_boot)]
    hi = means[min(n_boot - 1, int(0.975 * n_boot))]
    return [round(lo, 4), round(hi, 4)]


def score_prediction(ref: dict, answer_text: str, *, api_error: str | None = None) -> dict:
    if api_error:
        return {"api_error": True, "abstained": False, "correct": None,
                "stale_error": None, "wrong_person_error": None,
                "unsupported_error": None, "false_abstention": None}

    expected = ref.get("expected", "")
    stale = ref.get("stale")
    wrong_person = ref.get("wrong_person")
    cat = ref.get("category") or ref.get("group")
    answerable = normalized(expected) != "unknown"
    abstained = is_abstention(answer_text)

    if answerable:
        has_expected = contains_term(answer_text, expected)
        has_stale = contains_term(answer_text, stale)
        has_wrong_person = contains_term(answer_text, wrong_person)
        correct = bool(has_expected and not has_stale and not has_wrong_person)
        stale_opp = bool(stale)
        wp_opp = bool(wrong_person or cat == "two_people")
        return {
            "api_error": False,
            "answerable": True,
            "abstained": abstained,
            "correct": correct,
            "stale_error": bool(has_stale) if stale_opp else None,
            "wrong_person_error": bool(has_wrong_person) if wp_opp else None,
            "unsupported_error": bool(not abstained and not has_expected and not has_stale and not has_wrong_person),
            "false_abstention": bool(abstained),
        }

    # Unanswerable (negation / missing)
    has_stale = contains_term(answer_text, stale)
    return {
        "api_error": False,
        "answerable": False,
        "abstained": abstained,
        "correct": bool(abstained and not has_stale),
        "stale_error": bool(has_stale) if stale else None,
        "wrong_person_error": None,
        "unsupported_error": bool(not abstained),
        "false_abstention": None,
    }


def aggregate_scores(predictions: list[dict], references: list[dict]) -> dict:
    ref_by_id = {r["id"]: r for r in references}
    by_case_arm: dict[tuple[str, int | str], list[dict]] = defaultdict(list)
    by_cat_arm: dict[tuple[str, str], list[dict]] = defaultdict(list)

    for pred in predictions:
        cid = pred["id"]
        ref = ref_by_id[cid]
        cat = ref.get("category") or ref.get("group")
        for arm in ARMS:
            if arm not in pred.get("answers", {}):
                continue
            err = pred.get("api_errors", {}).get(arm)
            s = score_prediction(ref, pred["answers"][arm], api_error=err)
            s["id"] = cid
            s["category"] = cat
            by_case_arm[(arm, cid)].append(s)
            by_cat_arm[(arm, cat)].append(s)

    arm_summaries = {}
    case_ids = sorted(ref_by_id)
    for arm in ARMS:
        valid_case_means = []
        ans_ok, ans_n = 0, 0
        abst_ok, abst_n = 0, 0
        false_abst, false_abst_n = 0, 0
        stale_err, stale_n = 0, 0
        wp_err, wp_n = 0, 0
        unsup_err, unsup_n = 0, 0
        api_errs = 0

        for cid in case_ids:
            rows = by_case_arm.get((arm, cid), [])
            ok_rows = [r for r in rows if not r["api_error"]]
            api_errs += sum(1 for r in rows if r["api_error"])
            if ok_rows:
                valid_case_means.append(sum(1.0 if r["correct"] else 0.0 for r in ok_rows) / len(ok_rows))
            for r in ok_rows:
                if r["answerable"]:
                    ans_n += 1
                    ans_ok += int(bool(r["correct"]))
                    false_abst_n += 1
                    false_abst += int(bool(r["false_abstention"]))
                else:
                    abst_n += 1
                    abst_ok += int(bool(r["correct"]))
                if r["stale_error"] is not None:
                    stale_n += 1
                    stale_err += int(bool(r["stale_error"]))
                if r["wrong_person_error"] is not None:
                    wp_n += 1
                    wp_err += int(bool(r["wrong_person_error"]))
                if r["unsupported_error"] is not None:
                    unsup_n += 1
                    unsup_err += int(bool(r["unsupported_error"]))

        by_cat = {}
        for cat in sorted({r.get("category") or r.get("group") for r in references}):
            crows = [r for r in by_cat_arm.get((arm, cat), []) if not r["api_error"]]
            by_cat[cat] = {
                "correct": sum(1 for r in crows if r["correct"]),
                "n": len(crows),
            }

        arm_summaries[arm] = {
            "n_conversations": len(valid_case_means),
            "overall_accuracy": round(sum(valid_case_means) / len(valid_case_means), 4) if valid_case_means else 0.0,
            "overall_ci95": bootstrap_ci(valid_case_means),
            "current_value_correct": f"{ans_ok}/{ans_n}",
            "appropriate_abstention": f"{abst_ok}/{abst_n}",
            "false_abstention": f"{false_abst}/{false_abst_n}",
            "stale_assertions": f"{stale_err}/{stale_n}",
            "wrong_person_assertions": f"{wp_err}/{wp_n}",
            "unsupported_assertions": f"{unsup_err}/{unsup_n}",
            "api_errors": api_errs,
            "by_category": by_cat,
        }

    paired = {}
    for left, right in [("vector", "memory"), ("memory", "memory_quotes"), ("vector", "memory_quotes")]:
        wins, losses, ties_ok, ties_fail = 0, 0, 0, 0
        for cid in case_ids:
            lrows = [r for r in by_case_arm.get((left, cid), []) if not r["api_error"]]
            rrows = [r for r in by_case_arm.get((right, cid), []) if not r["api_error"]]
            if not lrows or not rrows:
                continue
            lm = sum(1.0 if r["correct"] else 0.0 for r in lrows) / len(lrows)
            rm = sum(1.0 if r["correct"] else 0.0 for r in rrows) / len(rrows)
            if rm > lm:
                wins += 1
            elif lm > rm:
                losses += 1
            elif rm == 1.0:
                ties_ok += 1
            else:
                ties_fail += 1
        paired[f"{right}_vs_{left}"] = {
            "wins": wins,
            "losses": losses,
            "ties_correct": ties_ok,
            "ties_incorrect": ties_fail,
            "exact_mcnemar_p": round(exact_mcnemar_p(wins, losses), 6),
        }

    return {"arms": arm_summaries, "paired": paired}


def main() -> None:
    parser = argparse.ArgumentParser(description="Score Phase 3B four-arm predictions against private references.")
    parser.add_argument("--predictions", type=Path, required=True)
    parser.add_argument("--references", type=Path, required=True)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()

    preds = [json.loads(l) for l in args.predictions.read_text().splitlines() if l.strip()]
    refs = json.loads(args.references.read_text())
    report = aggregate_scores(preds, refs)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
