"""Run the frozen 62-case local-reader comparison with an OpenAI API project."""
import argparse
from collections import Counter, defaultdict
import hashlib
import json
import os
import random
import sys
from statistics import mean
from time import perf_counter
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from run import ARMS, OUT, ROOT, cases, reader_prompt, score


def api(key, path, payload=None):
    request = Request("https://api.openai.com/v1/" + path,
                      headers={"Content-Type": "application/json", "Authorization": "Bearer " + key},
                      data=None if payload is None else json.dumps(payload).encode())
    try:
        with urlopen(request, timeout=180) as response:
            return json.load(response)
    except HTTPError as exc:
        raise RuntimeError(f"OpenAI {path} returned HTTP {exc.code}: " +
                           exc.read().decode(errors="replace").replace(key, "[redacted]")) from exc


def fixtures():
    items = list(cases())
    counts = Counter(d for d, *_ in items)
    if counts != {"locomo":49, "correction":6, "longmemeval":7} or len({(r[0],r[1]) for r in items}) != 62:
        raise ValueError("Expected the 62 distinct cases used by the local reader evaluation")
    for dataset, case, question, contexts, reference, stale in items:
        arms = list(ARMS)
        random.Random(case).shuffle(arms)
        for arm in arms:
            yield dataset, case, question, contexts[arm], reference, stale, arm


def evaluate(key, model, path):
    rows = {}
    if path.exists():
        for line in path.read_text().splitlines():
            row = json.loads(line)
            rows[row["fingerprint"]] = row
    groups = defaultdict(list)
    for dataset, case, question, context, reference, stale, arm in fixtures():
        payload = dict(model=model, input=reader_prompt(dataset, context, question), store=False, max_output_tokens=96)
        if dataset == "locomo":
            payload["text"] = {"format":{"type":"json_schema", "name":"choice", "strict":True,
                "schema":{"type":"object", "properties":{"answer":{"type":"string","enum":list("ABCDEFGHIJ")}},
                          "required":["answer"], "additionalProperties":False}}}
        fingerprint = hashlib.sha256(json.dumps([payload, dataset, case, arm, reference, stale]).encode()).hexdigest()
        if fingerprint not in rows:
            start = perf_counter()
            result = api(key, "responses", payload)
            status = result["status"]
            if status not in ("completed","incomplete"):
                raise RuntimeError(f"Unscorable API status {status}")
            parts = [part for message in result["output"] if message["type"] == "message" for part in message["content"]]
            answer = "".join(p["text"] for p in parts if p["type"] == "output_text").strip()
            if dataset == "locomo" and answer:
                try:
                    answer = json.loads(answer)["answer"]
                except (ValueError, KeyError, TypeError):
                    if status == "completed":
                        raise ValueError("Invalid completed choice")
                    answer = ""
            row = dict(dataset=dataset, case=case, arm=arm, model=model, returned_model=result["model"],
                       question=question, context=context, answer=answer, reference=reference,
                       status=status, incomplete_details=result.get("incomplete_details"), usage=result.get("usage"),
                       refused=any(p["type"]=="refusal" for p in parts), seconds=perf_counter()-start,
                       fingerprint=fingerprint, **score(dataset, answer, reference, stale))
            with path.open("a") as out:
                print(json.dumps(row), file=out)
            rows[fingerprint] = row
        groups[dataset, arm].append(rows[fingerprint])
    for (dataset, arm), group in groups.items():
        metric = "f1" if dataset == "longmemeval" else "correct"
        print(model, dataset, arm, metric, round(mean(r[metric] for r in group), 3), "n =", len(group))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", action="append", default=[])
    parser.add_argument("--list-models", action="store_true")
    parser.add_argument("--check", action="store_true", help="Validate fixtures without making requests")
    args = parser.parse_args()
    if args.check:
        print(len(list(fixtures())), "matched requests per model")
        return
    key = os.getenv("OPENAI_API_KEY")
    if not key:
        try:
            from dotenv import dotenv_values
            key = dotenv_values(ROOT/"backend/.env").get("OPENAI_API_KEY")
        except ImportError:
            pass
    if not key:
        parser.error("Set OPENAI_API_KEY in the environment or backend/.env (use backend/.venv/bin/python)")
    available = {m["id"] for m in api(key, "models")["data"]}
    if args.list_models:
        print("\n".join(sorted(available)))
        return
    if not args.model or set(args.model)-available:
        parser.error("Choose an accessible Responses-compatible model ID using --list-models")
    for model in dict.fromkeys(args.model):
        evaluate(key, model, OUT/"openai_predictions.jsonl")


if __name__ == "__main__":
    try:
        main()
    except (OSError, RuntimeError, ValueError) as exc:
        sys.exit(str(exc))
