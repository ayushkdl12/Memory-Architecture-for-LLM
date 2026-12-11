"""Reconcile historical synthetic results and export paired answers with source-turn labels."""
import csv
import json
import re
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
DATA = HERE.parent / "synthetic"
ARMS = ("stateless", "vector", "memory")


def normalized(text):
    return " ".join(re.findall(r"\w+", text.casefold()))


def audit():
    cases = json.loads((DATA/"test_cases.json").read_text())
    saved = [json.loads(line) for line in (DATA/"test_results.jsonl").read_text().splitlines()]
    by_id = {r["id"]: r for r in saved}
    assert len(cases) == len(saved) == len(by_id) == 150
    assert {r["id"] for r in cases} == set(by_id)
    counts = Counter()
    exports = []
    for case in cases:
        result = by_id[case["id"]]
        assert result["group"] == case["group"]
        assert set(result["answers"]) == set(ARMS)
        current = normalized(case["expected"])
        stale = normalized(case["stale"] or "")
        evidence, = [i for i,t in enumerate(case["turns"],1) if current in normalized(t)]
        if stale:
            assert any(stale in normalized(t) for t in case["turns"][:evidence-1])
        for arm in ARMS:
            answer = result["answers"][arm]
            correct = current in normalized(answer) and not (stale and stale in normalized(answer))
            assert bool(correct) == result["correct"][arm]
            counts[case["group"],arm] += bool(correct)
            exports.append(dict(case_id=case["id"],group=case["group"],system=arm,query=case["query"],
                                reference=case["expected"],stale=case["stale"],gold_turn=evidence,
                                answer=answer,correct=int(bool(correct))))
    with (HERE/"paired_answers.csv").open("w",newline="") as out:
        writer = csv.DictWriter(out,fieldnames=exports[0].keys())
        writer.writeheader()
        writer.writerows(exports)
    print(dict(counts))


if __name__ == "__main__":
    audit()
