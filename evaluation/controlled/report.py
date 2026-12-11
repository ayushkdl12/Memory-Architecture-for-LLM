"""Publish complete machine results, prepare blinded rating sheets and optionally score them."""
import argparse
import csv
import hashlib
import json
import random
from pathlib import Path
from statistics import mean, median

OUT = Path(__file__).resolve().parent
ARMS = ("none", "vector", "architecture")
KINDS = ("current", "recall", "unknown", "initiative", "neutral")
DIMENSIONS = ("factual_consistency", "relevance", "initiative", "professional_tone")


def prepare_review(cases, rows, reviewer):
    rng = random.Random(71903 + reviewer)
    samples = [(case_id, row) for case_id, case_rows in rows.items() for row in case_rows
               if row["kind"] in ("current", "initiative", "neutral")]
    rng.shuffle(samples)
    sheet = []
    key = {}
    for n, (case_id, row) in enumerate(samples, 1):
        code = f"R{reviewer}-{n:03d}"
        sheet.append(dict(code=code, history=" | ".join(cases[case_id]["sessions"]),
                          request=row["question"], reply=row["answer"],
                          **dict.fromkeys(DIMENSIONS, ""), notes=""))
        key[code] = (case_id, row["kind"], row["arm"])
    path = OUT/f"reviewer-{reviewer}.csv"
    # Each template is reproducible. Preserve any ratings entered in the original sheet.
    if not path.exists():
        with path.open("w", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=list(sheet[0]))
            writer.writeheader()
            writer.writerows(sheet)
    return key, {r["code"]:r for r in sheet}


def linear_weighted_kappa(ratings_a: list[int], ratings_b: list[int], *, min_score: int = 1, max_score: int = 3) -> float | None:
    """Compute linearly weighted Cohen's kappa on ordinal scores [min_score..max_score].

    Returns None when expected disagreement is zero (undefined).
    """
    n = len(ratings_a)
    if n == 0 or len(ratings_b) != n:
        return None
    k = max_score - min_score + 1
    span = float(max_score - min_score)
    observed = [[0] * k for _ in range(k)]
    hist_a = [0] * k
    hist_b = [0] * k
    for a_val, b_val in zip(ratings_a, ratings_b):
        ia = a_val - min_score
        ib = b_val - min_score
        observed[ia][ib] += 1
        hist_a[ia] += 1
        hist_b[ib] += 1

    obs_disagree = 0.0
    exp_disagree = 0.0
    for i in range(k):
        for j in range(k):
            w = abs(i - j) / span
            obs_disagree += w * (observed[i][j] / n)
            exp_disagree += w * ((hist_a[i] / n) * (hist_b[j] / n))
    if exp_disagree == 0.0:
        return None
    return round(1.0 - (obs_disagree / exp_disagree), 4)


def load_ratings(path, key, original):
    scores = {}
    with path.open(newline="", encoding="utf-8-sig") as stream:
        for row in csv.DictReader(stream):
            code = row["code"]
            if code not in key or key[code] in scores:
                raise ValueError(f"Unexpected or duplicate code {code}")
            if any(row[field] != original[code][field] for field in ("history", "request", "reply")):
                raise ValueError(f"Changed prompt or reply in {code}")
            values = [int(row[d]) for d in DIMENSIONS]
            if any(v not in (1, 2, 3) for v in values):
                raise ValueError(f"Scores must be 1–3 in {code}")
            if 1 in values and not (row.get("notes") or "").strip():
                raise ValueError(f"Score of 1 requires a short note in {code}")
            scores[key[code]] = values
    if set(scores) != set(key.values()):
        raise ValueError("Incomplete rating sheet")
    return scores


def publish(rating_paths, private_output: Path | None = None):
    cases = {c["id"]:c for c in json.loads((OUT/"cases.json").read_text())}
    records = [json.loads(l) for l in (OUT/"responses.jsonl").read_text().splitlines()]
    if len(records) != len(cases) or {r["id"] for r in records} != set(cases):
        raise ValueError("Expected one complete result for every frozen conversation")
    ref = records[0]["protocol"]
    if ref["cases_sha256"] != hashlib.sha256((OUT/"cases.json").read_bytes()).hexdigest():
        raise ValueError("Cases changed since evaluation")
    by_case = {}
    for r in records:
        rows = r["results"]
        if r["protocol"] != ref or len(rows) != 15 or {(v["kind"],v["arm"]) for v in rows} != {
                (kind, arm) for kind in KINDS for arm in ARMS}:
            raise ValueError("Incomplete or mixed prediction run")
        by_case[r["id"]] = rows
    stats = {}
    for arm in ARMS:
        rows = [p for batch in by_case.values() for p in batch if p["arm"] == arm]
        stats[arm] = dict(correct={k:sum(p["correct"] for p in rows if p["kind"] == k)
                                   for k in KINDS[:3]},
                          median_seconds=median(p["seconds"] for p in rows),
                          median_ingestion_seconds=0 if arm=="none" else median(r["ingestion_seconds"][arm] for r in records))
    public = dict(conversations=len(cases), stats=stats, human=None)
    public["questions"] = []
    for case_id, rows in by_case.items():
        for kind in KINDS[:3]:
            entries = [r for r in rows if r["kind"] == kind]
            reference = "Unknown" if kind == "unknown" else cases[case_id][kind][1]
            public["questions"].append(dict(case=case_id, kind=kind, question=entries[0]["question"],
                                            reference=reference, sources=cases[case_id]["sessions"],
                                            active_atoms=next(r["active_atoms"] for r in records if r["id"]==case_id),
                                            contexts={r["arm"]:r["context"] for r in entries}, answers={r["arm"]:r["answer"] for r in entries}))
    packets = [prepare_review(cases, by_case, reviewer) for reviewer in (1,2)]
    if rating_paths:
        a,b = [load_ratings(path,*packet) for path,packet in zip(rating_paths,packets)]
        keys = sorted(a)
        kappas = {
            d: linear_weighted_kappa([a[k][i] for k in keys], [b[k][i] for k in keys])
            for i, d in enumerate(DIMENSIONS)
        }
        distributions = {
            arm: {
                d: {str(v): sum(1 for k in keys if k[2] == arm for val in (a[k][i], b[k][i]) if val == v)
                    for v in (1, 2, 3)}
                for i, d in enumerate(DIMENSIONS)
            }
            for arm in ARMS
        }
        public["human"] = dict(
            matched_n=len(keys),
            mean_by_arm={arm:{d:mean((a[k][i]+b[k][i])/2 for k in keys if k[2]==arm)
                              for i,d in enumerate(DIMENSIONS)} for arm in ARMS},
            exact_agreement={d:mean(a[k][i]==b[k][i] for k in keys) for i,d in enumerate(DIMENSIONS)},
            linear_weighted_kappa=kappas,
            rating_distributions=distributions,
        )
    dest = private_output if private_output is not None else (OUT.parents[1]/"frontend/public/controlled-summary.json")
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(json.dumps(public,indent=2)+"\n")
    print(json.dumps({k:v for k,v in public.items() if k != "questions"},indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ratings", nargs=2, type=Path)
    parser.add_argument("--private-output", type=Path, help="Write summary to a private path instead of frontend/public.")
    args = parser.parse_args()
    publish(args.ratings, private_output=args.private_output)
