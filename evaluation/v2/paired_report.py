"""Recompute six-case paired scores from private, complete S0–S9 runs."""
import argparse
import hashlib
import json
from pathlib import Path
import re

CASES = Path(__file__).resolve().parents[1] / "grounding" / "cases.json"
ARMS = tuple(f"S{i}" for i in range(10))


def score(path):
    data = CASES.read_bytes()
    expected = {case[0]: case for case in json.loads(data)}
    rows = [json.loads(line) for line in path.read_bytes().splitlines()]
    if len(rows) != len(expected) or {row["id"] for row in rows} != set(expected):
        raise ValueError("Missing or duplicate case")
    totals = {arm: dict(correct=0, stale=0, injected=0) for arm in ARMS}
    for row in rows:
        _, old, new, question, target, stale = expected[row["id"]]
        if (row["cases_sha256"] != hashlib.sha256(data).hexdigest()
                or row["turns"] != [old, new] or row["question"] != question
                or set(row["results"]) != set(ARMS)):
            raise ValueError("Fixture or arm mismatch")
        results = row["results"]
        if (sorted(results["S1"]["raw_ranked"]) != sorted(results["S2"]["raw_ranked"])
                or results["S0"]["context"]
                or len(results["S7"]["context"].encode()) != len(results["S9"]["context"].encode())):
            raise ValueError("Unmatched controls")
        for arm, result in results.items():
            text, context = result["answer"], result["context"]
            if not text.strip() or len(context.encode()) > 768:
                raise ValueError("Empty response or oversized context")
            def mentions(term, source):
                return bool(re.search(r"(?<!\w)" + re.escape(term) + r"(?!\w)", source, re.I))
            obsolete = mentions(stale, text)
            correct = mentions(target, text) and not obsolete
            injected = mentions(target, context)
            if (correct, obsolete, injected) != (result["correct"], result["stale_mentioned"], result["injected"]):
                raise ValueError("Stored score mismatch")
            totals[arm]["correct"] += correct
            totals[arm]["stale"] += obsolete
            totals[arm]["injected"] += injected
    return totals


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    print(json.dumps(score(parser.parse_args().path), indent=2))
