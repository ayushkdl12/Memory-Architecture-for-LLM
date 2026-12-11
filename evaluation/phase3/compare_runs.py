"""Validate paired development replays and report case-level changes offline."""
import argparse
import json
import re
from pathlib import Path

HERE = Path(__file__).resolve().parent
ARMS = ("stateless", "vector", "memory", "memory_quotes")


def normalize(text):
    return " ".join(re.findall(r"\w+", text.casefold()))


def load(path, cases):
    rows = {}
    for line in path.read_text().splitlines():
        row = json.loads(line)
        key = row["id"]
        if key in rows or key not in cases or row.get("case") != cases[key]:
            raise ValueError(f"{path}: duplicate or mismatched case {key}")
        case = cases[key]
        for arm in ARMS:
            answer = normalize(row["answers"][arm])
            stale = normalize(case["stale"] or "")
            correct = normalize(case["expected"]) in answer and not (stale and stale in answer)
            if bool(correct) != row["correct"][arm]:
                raise ValueError(f"{path}: inconsistent score for {key}, {arm}")
        rows[key] = row
    if rows.keys() != cases.keys():
        raise ValueError(f"{path}: missing cases {cases.keys() - rows.keys()}")
    return rows


def compare(before, after):
    fixtures = json.loads((HERE / "untouched_holdout.json").read_text())
    cases = {c["id"]: c for c in fixtures}
    if len(cases) != 30 or len(fixtures) != len(cases):
        raise ValueError("Expected 30 unique development cases")
    old, new = load(before, cases), load(after, cases)
    for group in [*dict.fromkeys(c["group"] for c in fixtures), "overall"]:
        ids = [i for i in cases if group == "overall" or cases[i]["group"] == group]
        print(f"{group} (n={len(ids)})")
        for arm in ARMS:
            previous = {i for i in ids if old[i]["correct"][arm]}
            current = {i for i in ids if new[i]["correct"][arm]}
            print(f"  {arm}: {len(previous)} -> {len(current)}"
                  f"  gains {sorted(current - previous)}  losses {sorted(previous - current)}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--before", type=Path, default=HERE / "case6_fix_results.jsonl")
    parser.add_argument("--after", type=Path, default=HERE / "final_results.jsonl")
    args = parser.parse_args()
    compare(args.before, args.after)
