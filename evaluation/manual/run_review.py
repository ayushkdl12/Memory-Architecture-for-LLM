"""Generate blinded Excel review packets from the fictional dialogue set."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import random
import sys

from openpyxl import load_workbook

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "phase3b"))
import four_arm_runner as runner
if __package__:
    from .validate_results import validate_question
else:
    from validate_results import validate_question

ARMS = {"No memory": "stateless", "Raw vector": "vector", "Structured memory": "memory"}


def cases():
    records = json.loads((HERE / "dialogues.json").read_text(encoding="utf-8"))
    for record in records:
        conv = record["conversation"]
        turns = []
        for index in range(1, 4):
            session = f"session_{index}"
            date = conv[session + "_date_time"]
            for line in conv[session]:
                # Both fictional speakers are supplied as labelled transcript evidence.
                turns.append(dict(turn_id=line["dia_id"], session_id=session, speaker="user",
                                  timestamp=date, content=f"{line['speaker']}: {line['text']}"))
        for question in record["qa"]:
            yield dict(id=question["id"], query=question["question"], turns=turns)


def export(folder, answers):
    organizer = load_workbook(HERE / "Organizer.xlsx", read_only=True)
    mapping = {code: (qid, ARMS[arm]) for code, qid, _, _, arm
               in organizer["Code map"].iter_rows(min_row=2, values_only=True)}
    for number in (1, 2):
        book = load_workbook(HERE / "Reviewer.xlsx")
        sheet = book["Ratings"]
        rows = list(sheet.iter_rows(min_row=2, values_only=True))
        random.Random(number).shuffle(rows)
        for i, row in enumerate(rows, 2):
            code, qid, pair, question = row[:4]
            key, arm = mapping[code]
            if key != qid:
                raise ValueError(f"Invalid question mapping for {code}")
            for j, value in enumerate([code, qid, pair, question, answers[qid][arm]], 1):
                cell = sheet.cell(i, j)
                cell.value = value
                cell.data_type = "s"
        target = folder / f"reviewer-{number}.xlsx"
        if not target.exists():
            book.save(target)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", default="llama3.2:3b", help="Reader model")
    parser.add_argument("--extractor-model", default=None,
                        help="Extraction model (defaults to --model). Use --model X "
                             "--extractor-model llama3.2:3b for the fixed-extractor comparison.")
    parser.add_argument("--reader-max-tokens", type=int, default=512,
                        help="Generation budget for the reader (30 is too small for reasoning models)")
    parser.add_argument("--reader-timeout", type=int, default=900)
    parser.add_argument("--smoke", action="store_true", help="Run one question only")
    args = parser.parse_args()
    extractor_model = args.extractor_model or args.model
    runner._require_isolated_db()
    os.environ.update(LLM_PROVIDER="ollama", OLLAMA_CHAT_MODEL=extractor_model,
                      OLLAMA_BASE_URL="http://127.0.0.1:11434", OLLAMA_EMBED_MODEL="all-minilm")
    response = runner.requests.get("http://127.0.0.1:11434/api/tags", timeout=10)
    response.raise_for_status()
    tags = {item["name"]: item["digest"] for item in response.json()["models"]}
    models = list(dict.fromkeys([args.model, extractor_model, "all-minilm:latest"]))
    for model in models:
        if model not in tags:
            raise SystemExit(f"Run ollama pull {model} first")
    fingerprint = hashlib.sha256()
    fingerprint.update(json.dumps([args.model, extractor_model, args.reader_max_tokens,
                                   args.reader_timeout]).encode())
    for model in models:
        fingerprint.update(tags[model].encode())
    for path in [HERE / "dialogues.json", Path(__file__), Path(runner.__file__),
                 *sorted((HERE.parents[1] / "backend/app").rglob("*.py"))]:
        fingerprint.update(path.read_bytes())
    folder = HERE / "local-runs" / fingerprint.hexdigest()[:16]
    folder.mkdir(parents=True, exist_ok=True)
    print(folder, flush=True)
    answers = {}
    for case in cases():
        target = folder / (case["id"] + ".json")
        if not target.exists():
            # Reasoning readers spend the whole budget on hidden reasoning and
            # return an empty final answer unless thinking is disabled; the
            # same setting is used for every arm of a given model.
            think = False if args.model.startswith(("deepseek-r1", "qwen3")) else None
            pred, trace = runner.run_case(
                case, model=args.model, num_predict=args.reader_max_tokens,
                think=think, request_timeout=args.reader_timeout)
            if pred["api_errors"] or any(not text.strip() for text in pred["answers"].values()):
                raise RuntimeError(f"Reader failure for {case['id']}: {pred['api_errors']}")
            tmp = target.with_suffix(".tmp")
            tmp.write_text(json.dumps(dict(prediction=pred, trace=trace,
                                           models={name: tags[name] for name in models}),
                                      indent=2, default=str), encoding="utf-8")
            tmp.replace(target)
        errors = []
        pred = validate_question(target, errors)
        if errors or pred is None:
            raise ValueError(errors)
        answers[case["id"]] = pred["answers"]
        print(f"{case['id']} ready", flush=True)
        if args.smoke:
            return
    export(folder, answers)


if __name__ == "__main__":
    main()
