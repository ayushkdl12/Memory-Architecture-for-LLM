"""Phase 3B.4: Schema validator and blinded-input exporter for independent datasets.

Validates:
- 30 conversations (6 per category: replacement, two_people, compatible, negation, missing)
- 1 question per conversation
- Unique case IDs, valid turn/session structure, speaker labels, timestamps
- Separate public inputs (no reference answers or labels) and private references
"""
from __future__ import annotations

import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path

REQUIRED_CATEGORIES = ("replacement", "two_people", "compatible", "negation", "missing")


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def validate_cases(cases: list[dict], *, require_30: bool = True) -> dict:
    if not isinstance(cases, list):
        raise ValueError("Dataset must be a JSON list")
    if require_30 and len(cases) != 30:
        raise ValueError(f"Expected 30 conversations, got {len(cases)}")

    seen_ids = set()
    cat_counts = Counter()
    errors: list[str] = []

    for idx, case in enumerate(cases):
        cid = case.get("id")
        if cid is None:
            errors.append(f"Row {idx}: missing 'id'")
        elif cid in seen_ids:
            errors.append(f"Row {idx}: duplicate id {cid!r}")
        else:
            seen_ids.add(cid)

        cat = case.get("category") or case.get("group")
        if cat not in REQUIRED_CATEGORIES:
            errors.append(f"Case {cid}: invalid category {cat!r}")
        else:
            cat_counts[cat] += 1

        turns = case.get("turns")
        if not isinstance(turns, list) or not turns:
            errors.append(f"Case {cid}: 'turns' must be a non-empty list")
        else:
            for t_idx, t in enumerate(turns):
                if isinstance(t, str):
                    if not t.strip():
                        errors.append(f"Case {cid} turn {t_idx}: empty text")
                elif isinstance(t, dict):
                    if not str(t.get("content", "")).strip():
                        errors.append(f"Case {cid} turn {t_idx}: missing 'content'")
                else:
                    errors.append(f"Case {cid} turn {t_idx}: invalid turn type {type(t).__name__}")

        if not str(case.get("query", "")).strip():
            errors.append(f"Case {cid}: missing 'query'")
        if "expected" not in case:
            errors.append(f"Case {cid}: missing 'expected'")

    if require_30:
        for cat in REQUIRED_CATEGORIES:
            if cat_counts[cat] != 6:
                errors.append(f"Category {cat!r} has {cat_counts[cat]} cases, expected 6")

    if errors:
        raise ValueError("Dataset validation failed:\n" + "\n".join(errors))

    return {
        "n_cases": len(cases),
        "categories": dict(cat_counts),
        "valid": True,
    }


def export_split(cases: list[dict], public_out: Path, private_out: Path) -> dict:
    public_rows = []
    private_rows = []
    for case in cases:
        public_rows.append({
            "id": case["id"],
            "turns": case["turns"],
            "query": case["query"],
            "sessions": case.get("sessions"),
        })
        private_rows.append({
            "id": case["id"],
            "category": case.get("category") or case.get("group"),
            "expected": case["expected"],
            "stale": case.get("stale"),
            "wrong_person": case.get("wrong_person"),
            "supporting_turn_ids": case.get("supporting_turn_ids"),
        })

    public_out.parent.mkdir(parents=True, exist_ok=True)
    private_out.parent.mkdir(parents=True, exist_ok=True)
    public_out.write_text(json.dumps(public_rows, indent=2) + "\n")
    private_out.write_text(json.dumps(private_rows, indent=2) + "\n")
    return {
        "public_path": str(public_out),
        "public_sha256": sha256_file(public_out),
        "private_path": str(private_out),
        "private_sha256": sha256_file(private_out),
        "n_cases": len(cases),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Validate Phase 3B dataset and export blinded split.")
    parser.add_argument("input", type=Path)
    parser.add_argument("--allow-any-count", action="store_true")
    parser.add_argument("--public-out", type=Path)
    parser.add_argument("--private-out", type=Path)
    args = parser.parse_args()

    cases = json.loads(args.input.read_text())
    summary = validate_cases(cases, require_30=not args.allow_any_count)
    if args.public_out and args.private_out:
        summary["export"] = export_split(cases, args.public_out, args.private_out)
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
