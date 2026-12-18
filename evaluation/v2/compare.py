"""Local matched-case mention diagnostics. Never pool retries or print answers."""
import argparse
import hashlib
import json
import re

from .pilot import DATA, ROOT, add_modes, options, prepare, run_folder
from .status import check


def matched(cases, rows, arms):
    answers = {(row["case"], row["arm"]): row["answer"].casefold()
               for row in rows if "arm" in row}
    common = [case for case in cases
              if all((case["id"], arm) in answers for arm in arms)]
    scores = {}
    for arm in arms:
        clean = stale = 0
        for case in common:
            answer = answers[case["id"], arm]
            old = case["stale"].casefold() in answer
            stale += old
            clean += not old and case["expected"].casefold() in answer
        scores[arm] = [clean, stale]
    return len(common), scores


def report(root, data, revision, think=None):
    if root.resolve() != root or not re.fullmatch("[0-9a-f]{7,40}", revision):
        raise ValueError("Expected direct run directory and Git commit prefix")
    cases = [json.loads(line) for line in data.splitlines()]
    arms = tuple(prepare(cases[0]))
    expected = {(case["id"], arm) for case in cases for arm in arms}
    digest = hashlib.sha256(data).hexdigest()
    best = {}
    for path in sorted(root.glob("pilot-*.jsonl"), key=lambda p: (p.lstat().st_mtime_ns, p.name)):
        state = check(path, expected, digest)
        if state not in {"complete", "partial"}:
            continue
        try:
            header, *rows = map(json.loads, path.read_text(encoding="utf8").splitlines())
            commit = header["commit"]
            if (not commit.startswith(revision) or header["options"] != options(think)
                    or header.get("think") != think):
                continue
            key = (commit, header["version"], header["model"]["tag"], header["model"]["digest"])
            count, scores = matched(cases, rows, arms)
            rank = (state == "complete", count)
            if key not in best or rank > best[key][0]:
                best[key] = rank, scores
        except (KeyError, ValueError, AttributeError, TypeError, OSError):
            continue
    for (commit, version, tag, model), ((complete, count), scores) in sorted(best.items()):
        yield dict(commit=commit, ollama=version, model=tag, digest=model[:12],
                   complete=complete, matched=count, total=len(cases), counts=scores)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--commit", required=True)
    add_modes(parser)
    args = parser.parse_args()
    results = list(report(run_folder(ROOT, args.think), DATA.read_bytes(), args.commit, args.think))
    if not results:
        raise SystemExit("No compatible pilot files for this revision")
    print("Counts per arm are [expected without stale, any stale] on matched cases only.")
    for result in results:
        print(json.dumps(result))
