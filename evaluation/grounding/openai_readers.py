"""Compare OpenAI answer models on the pilot's frozen retrieval outputs."""
import argparse
import json
import os
import re
import sys
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

PILOT = Path(__file__).with_name("results.jsonl")
ARMS = ("none", "raw", "atoms")


def request(key, path, payload=None):
    req = Request("https://api.openai.com/v1/" + path,
                  headers={"Authorization": "Bearer " + key, "Content-Type": "application/json"},
                  data=None if payload is None else json.dumps(payload).encode())
    try:
        with urlopen(req, timeout=180) as response:
            return json.load(response)
    except HTTPError as exc:
        detail = exc.read().decode(errors="replace")
        raise RuntimeError(f"OpenAI returned HTTP {exc.code}: {detail}") from exc


def contains(answer, value):
    return bool(re.search(r"(?<!\w)" + re.escape(value) + r"(?!\w)", answer, re.I))


def compare(key, models, cases, output):
    for case in cases:
        for arm in ARMS:
            context = case["results"][arm]["context"]
            prompt = ("Use current facts to answer briefly. If unavailable, answer Unknown.\n"
                      f"Context:\n{context}\nQuestion: {case['question']}")
            for model in models:
                response = request(key, "responses", {"model": model, "input": prompt, "store": False})
                if response.get("status") != "completed":
                    raise RuntimeError(f"Incomplete response for {model}, {case['id']}, {arm}")
                answer = "".join(part["text"] for item in response["output"]
                                 if item.get("type") == "message" for part in item["content"]
                                 if part.get("type") == "output_text").strip()
                if not answer:
                    raise RuntimeError(f"Empty answer for {model}, {case['id']}, {arm}")
                stale = contains(answer, case["stale"])
                row = dict(case=case["id"], arm=arm, requested_model=model,
                           returned_model=response["model"], answer=answer,
                           correct=contains(answer, case["expected"]) and not stale,
                           stale_mentioned=stale, context=context, usage=response.get("usage"))
                print(json.dumps(row), file=output, flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--list-models", action="store_true")
    parser.add_argument("--model", action="append", default=[])
    parser.add_argument("--output", type=Path, help="New JSONL file for individual responses")
    args = parser.parse_args()
    key = os.environ.get("OPENAI_API_KEY")
    if not key:
        parser.error("Set OPENAI_API_KEY in the environment")
    available = {m["id"] for m in request(key, "models")["data"]}
    if args.list_models:
        print("\n".join(sorted(available)))
        return
    if not args.model or not args.output:
        parser.error("Supply --model and --output, or use --list-models")
    missing = set(args.model) - available
    if missing:
        parser.error("Unavailable model IDs: " + ", ".join(sorted(missing)))
    cases = [json.loads(line) for line in PILOT.read_text().splitlines()]
    with args.output.open("x", encoding="utf-8") as output:
        compare(key, list(dict.fromkeys(args.model)), cases, output)


if __name__ == "__main__":
    try:
        main()
    except (RuntimeError, OSError) as exc:
        sys.exit(str(exc))
