"""Exploratory evidence presentation check on frozen single-slot fixtures only."""
import argparse
import json
import random

from .compare import matched
from .desktop_check import inventory, request
from .pilot import DATA, prepare, read


def presentations(case):
    original = prepare(case)["v2_single_slot"]
    source_id = json.loads(original)[-1]
    sources = {f"Session {i}": turn for i, turn in enumerate(case["turns"], 1)}
    source = source_id + " " + sources[source_id]
    if len(source.encode()) > 768:
        raise ValueError("Source exceeds pilot budget")
    return [("original", original), ("source", source)]


def run(tag):
    candidates = [m for m in inventory(request)["models"]
                  if m["reader_candidate"] and m["tag"] == tag]
    if len(candidates) != 1:
        raise ValueError("Expected one installed local reader")
    rng = random.Random(42)
    cases = [json.loads(line) for line in DATA.read_bytes().splitlines()]
    rows = []
    for case in cases:
        options = presentations(case)
        rng.shuffle(options)
        for arm, context in options:
            result = read(tag, case["question"], context)
            rows.append(dict(case=case["id"], arm=arm, answer=result["answer"]))
    if candidates[0] not in inventory(request)["models"]:
        raise RuntimeError("Model inventory changed")
    count, scores = matched(cases, rows, ("original", "source"))
    print("Matched cases", count, "[expected without stale, any stale]", scores)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", required=True)
    run(parser.parse_args().model)
