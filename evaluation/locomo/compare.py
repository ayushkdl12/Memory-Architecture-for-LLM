"""Run the closed-book arm and export the matched three-arm evaluation for the app."""
import argparse
import hashlib
import json
import re
from statistics import mean
from pathlib import Path
from paired import contrasts
from run import OUT, ROOT, ollama

QUESTIONS_SHA = "f40bfcae483766c92418a0ad436315c07a9cf9d709a0b1858451583b88acd126"
LETTERS = "ABCDEFGHIJ"


def records(path):
    return [json.loads(line) for line in path.read_text().splitlines()]


def index(rows, key):
    result = {r[key]: r for r in rows}
    if len(result) != len(rows):
        raise ValueError("Duplicate question IDs")
    return result


def turn_ids(labels):
    return {f"D{int(session)}:{int(turn)}" for session, turn in
            re.findall(r"D:?(\d+):(\d+)", str(labels))}


def retrieval_scores(vector, architecture):
    scores = [[], []]
    for conv in json.loads((ROOT / "data/locomo10.json").read_text()):
        valid = {turn["dia_id"] for turns in conv["conversation"].values()
                 if isinstance(turns, list) for turn in turns}
        for i, question in enumerate(conv["qa"]):
            qid = f"{conv['sample_id']}_q{i}"
            gold = turn_ids(question.get("evidence", [])) & valid
            if not gold:
                continue
            candidates = (vector[qid]["retrieved"], architecture[qid]["evidence_by_atom"])
            for arm, ranked in enumerate(candidates):
                covered = set()
                first = 0
                for rank, labels in enumerate(ranked[:8], 1):
                    hits = turn_ids(labels) & gold
                    if hits and not first:
                        first = rank
                    covered.update(hits)
                scores[arm].append((len(covered) / len(gold), bool(first), 1 / first if first else 0))
    return [dict(count=len(values), metrics=list(map(mean, zip(*values)))) for values in scores]


def choice_diagnostics(rows):
    shortest_correct = 0
    abstention_present = 0
    abstention_correct = 0
    for row in rows:
        choices = [s.strip() for s in row["choices"]]
        shortest = min(range(len(choices)), key=lambda i: len(choices[i]))
        shortest_correct += shortest == row["gold"]
        abstention_present += any(s.casefold() == "not answerable" for s in choices)
        abstention_correct += choices[row["gold"]].casefold() == "not answerable"
    return {"shortestCorrect": shortest_correct, "abstentionPresent": abstention_present,
            "abstentionCorrect": abstention_correct}


def fingerprint(path):
    with path.open("rb") as stream:
        digest = hashlib.sha256()
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def main(path):
    if fingerprint(path) != QUESTIONS_SHA:
        raise ValueError("Expected official MC10 questions at revision 7d59a04")
    # The official rows also contain entire dialogues. Retain only scoring fields.
    fields = ("question_id", "question_type", "question", "choices", "correct_choice_index")
    with path.open() as source:
        questions = index([{k: row[k] for k in fields} for row in map(json.loads, source)], "question_id")
    vector = index(records(OUT / "predictions.jsonl"), "id")
    architecture = index([r for r in records(OUT / "replay_predictions.jsonl")
                          if r["phase"] == "before"], "id")
    if questions.keys() != vector.keys() or questions.keys() != architecture.keys():
        raise ValueError("Incomplete comparison arms")
    cache = OUT / "closed_book_predictions.jsonl"
    closed = index(records(cache), "id") if cache.exists() else {}
    if closed.keys() - questions.keys():
        raise ValueError("Unexpected cached question IDs")
    output = []
    for qid, q in questions.items():
        gold = q["correct_choice_index"]
        for arm in (vector, architecture):
            if (gold, q["question_type"]) != (arm[qid]["gold"], arm[qid]["type"]):
                raise ValueError(f"Label mismatch for {qid}")
        if qid not in closed:
            prompt = ("Choose one answer. Respond with only its letter.\nQuestion: " + q["question"] +
                      "\n" + "\n".join(f"{letter}. {choice}" for letter, choice in zip(LETTERS, q["choices"])))
            reply = ollama("generate", model="llama3.2:3b", prompt=prompt, stream=False,
                           options={"temperature": 0, "seed": 42, "num_predict": 4},
                           format={"type": "string", "enum": list(LETTERS)})["response"].strip().strip('"')
            record = {"id": qid, "prediction": LETTERS.index(reply) if reply in list(LETTERS) else None}
            with cache.open("a") as stream:
                print(json.dumps(record), file=stream)
            closed[qid] = record
        output.append({"id": qid, "type": q["question_type"], "question": q["question"],
                       "choices": q["choices"], "gold": gold, "predictions": [
                           arm[qid]["prediction"] for arm in (closed, vector, architecture)]})
    dest = ROOT / "frontend/public/locomo-comparison.json"
    temp = dest.with_suffix(".tmp")
    report = {"protocol": {
                  "dataset": "LoCoMo-MC10", "source": "https://huggingface.co/datasets/Percena/locomo-mc10",
                  "attribution": "LoCoMo by Maharana et al., MC10 adaptation by Percena. Questions and choices reproduced with local model predictions.",
                  "dataset_license": "CC BY-NC 4.0", "revision": "7d59a04", "questions_sha256": QUESTIONS_SHA,
                  "prediction_order": ["no_memory", "vector_memory", "architecture_before_retention"],
                  "model": "llama3.2:3b", "temperature": 0, "seed": 42, "num_predict": 4,
                  "inputs_sha256": {p.name: fingerprint(p) for p in
                                    (cache, OUT / "predictions.jsonl", OUT / "replay_predictions.jsonl",
                                     ROOT / "data/locomo10.json")}},
              "questions": output, "choiceDiagnostics": choice_diagnostics(output),
              "comparisons": {
                  "All questions": contrasts(output),
                  "Non-adversarial": contrasts([r for r in output if r["type"] != "adversarial"]),
                  "adversarial": contrasts([r for r in output if r["type"] == "adversarial"]),
              },
              "retrieval": retrieval_scores(vector, architecture)}
    temp.write_text(json.dumps(report, separators=(",", ":")))
    temp.replace(dest)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("questions", type=Path)
    main(parser.parse_args().questions)
