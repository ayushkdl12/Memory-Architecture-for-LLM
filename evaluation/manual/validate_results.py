"""Validate a manual-evaluation run folder before it is used for review.

Checks every saved question file for:
- valid JSON with both the prediction and the trace,
- the four memory arms present with non-empty answers and no API errors
  (unless --allow-errors),
- a memory context that does not exceed the 768-byte budget,
- a trace whose ingestion covers every user turn and whose atom list is
  consistent with the ranked candidates,
- a complete set of question IDs (unless --allow-partial).

Exit code 0 only when all checks pass. Usage:
    python evaluation/manual/validate_results.py <run-folder> [--allow-partial]
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
ARMS = ("stateless", "vector", "memory", "memory_quotes")
BYTE_CEILING = 768


def expected_turns() -> dict[str, list[str]]:
    records = json.loads((HERE / "dialogues.json").read_text(encoding="utf-8"))
    return {
        q["id"]: [line["dia_id"] for i in range(1, 4)
                  for line in record["conversation"][f"session_{i}"]]
        for record in records for q in record["qa"]
    }


def validate_question(path: Path, errors: list[str]) -> dict | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001 - report, never raise
        errors.append(f"{path.name}: unreadable JSON ({exc})")
        return None
    pred, trace = data.get("prediction"), data.get("trace")
    if pred is None or trace is None:
        errors.append(f"{path.name}: missing prediction or trace")
        return None
    if pred.get("id") != path.stem or trace.get("id") != path.stem:
        errors.append(f"{path.name}: mismatched question ID")
    if trace.get("answers") != pred.get("answers"):
        errors.append(f"{path.name}: trace answers differ")
    for arm in ARMS:
        answer = pred.get("answers", {}).get(arm)
        if not isinstance(answer, str) or not answer.strip():
            errors.append(f"{path.name}: {arm} answer is empty")
        if arm in (pred.get("api_errors") or {}):
            errors.append(f"{path.name}: {arm} API error: {pred['api_errors'][arm]}")
        size = pred.get("metrics", {}).get("arms", {}).get(arm, {}).get("bytes")
        packed = trace.get("contexts", {}).get(arm, {})
        context = packed.get("context")
        if not isinstance(context, str) or len(context.encode()) != size or packed.get("bytes") != size:
            errors.append(f"{path.name}: {arm} inconsistent context bytes")
        if isinstance(size, int) and size > BYTE_CEILING:
            errors.append(f"{path.name}: {arm} context {size} > {BYTE_CEILING} bytes")
    ingestion = trace.get("ingestion") or []
    if [t.get("turn_id") for t in ingestion] != expected_turns().get(path.stem):
        errors.append(f"{path.name}: incomplete or misordered ingestion")
    atom_ids = {a["memory_id"] for a in trace.get("atoms") or []}
    ranked = set(trace.get("ranked_candidate_ids") or [])
    if not ranked <= atom_ids:
        errors.append(f"{path.name}: ranked candidates missing from atom list")
    return pred


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("folder", type=Path)
    parser.add_argument("--allow-partial", action="store_true")
    parser.add_argument("--allow-errors", action="store_true")
    args = parser.parse_args()

    expected = expected_turns()
    present = {p.stem for p in args.folder.glob("P*-Q*.json")}
    errors: list[str] = []
    if not present:
        errors.append("no question files")
    if not args.allow_partial:
        missing = sorted(set(expected) - present)
        if missing:
            errors.append(f"missing {len(missing)} question files, e.g. {missing[:5]}")
    extra = sorted(present - set(expected))
    if extra:
        errors.append(f"unexpected question files: {extra[:5]}")

    for qid in sorted(present & set(expected)):
        validate_question(args.folder / f"{qid}.json", errors)

    print(f"{args.folder}: {len(present)}/{len(expected)} question files")
    if args.allow_errors:
        errors = [e for e in errors if "API error" not in e]
    if errors:
        for error in errors[:20]:
            print("FAIL", error)
        raise SystemExit(1)
    print("OK: every checked file is complete and within budget")


if __name__ == "__main__":
    main()
