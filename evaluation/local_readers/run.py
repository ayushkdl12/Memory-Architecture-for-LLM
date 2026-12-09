"""Compare installed Ollama readers on frozen memory contexts."""
import hashlib
import json
import random
import re
from collections import Counter
from pathlib import Path
from urllib.request import Request, urlopen

OUT = Path(__file__).resolve().parent
ROOT = OUT.parents[1]
MODELS = ("llama3.2:3b", "qwen3:4b", "qwen2.5-coder:1.5b", "gemma3:1b")
ARMS = ("none", "vector", "architecture")
URL = "http://127.0.0.1:11434/api/"


def cases():
    for line in (ROOT/"evaluation/grounding/results.jsonl").read_text().splitlines():
        row = json.loads(line)
        contexts = {arm: row["results"][key]["context"] for arm, key in zip(ARMS, ("none","raw","atoms"))}
        yield "correction", row["id"], row["question"], contexts, row["expected"], row["stale"]
    for row in json.loads((ROOT/"frontend/public/longmemeval-pilot.json").read_text())["cases"]:
        contexts = {arm: row["arms"][arm]["context"] for arm in ARMS}
        yield "longmemeval", row["id"], row["question"], contexts, row["reference"], None
    mc = OUT/"locomo_contexts.json"
    if mc.exists():
        for row in json.loads(mc.read_text()):
            yield "locomo", row["id"], row["question"], row["contexts"], row["reference"], None


def score(dataset, answer, reference, stale):
    if dataset == "correction":
        def mentioned(term):
            return bool(re.search(r"(?<!\w)" + re.escape(term) + r"(?!\w)", answer, re.I))
        return dict(correct=mentioned(reference) and not mentioned(stale), stale=mentioned(stale))
    if dataset == "locomo":
        return dict(correct=answer.strip('"') == reference)
    a, b = [re.findall(r"\w+", str(s).casefold()) for s in (answer, reference)]
    overlap = sum((Counter(a) & Counter(b)).values())
    return dict(exact=a == b, f1=2 * overlap / (len(a)+len(b)) if a or b else 1)


def reader_prompt(dataset, context, question):
    instruction = ("Choose one letter from A to J using the context if available." if dataset == "locomo"
                   else "Use current facts to answer briefly. If unavailable, answer Unknown.")
    return f"{instruction}\nContext:\n{context}\nQuestion: {question}"


def main():
    with urlopen(URL+"tags") as response:
        digests = {x["name"]:x["digest"] for x in json.load(response)["models"]}
    path = OUT/"predictions.jsonl"
    done = set()
    if path.exists():
        done = {json.loads(line)["fingerprint"] for line in path.read_text().splitlines()}
    for model in MODELS:
        for dataset, key, question, contexts, reference, stale in cases():
            arms = list(ARMS)
            random.Random(key).shuffle(arms)
            for arm in arms:
                prompt = reader_prompt(dataset, contexts[arm], question)
                payload = dict(model=model, prompt=prompt, stream=False,
                               options=dict(temperature=0, seed=42, num_ctx=4096, num_predict=96))
                if dataset == "locomo":
                    payload["format"] = {"type":"string", "enum":list("ABCDEFGHIJ")}
                if model.startswith("qwen3:"):
                    # Ask Ollama to separate reasoning from final free-text answers.
                    # Letter-choice decoding directly constrains the reply to the enum.
                    payload["think"] = dataset != "locomo"
                identity = [digests[model], dataset, key, arm, payload, reference, stale]
                fingerprint = hashlib.sha256(json.dumps(identity).encode()).hexdigest()
                if fingerprint in done:
                    continue
                req = Request(URL+"generate", data=json.dumps(payload).encode(), headers={"Content-Type":"application/json"})
                with urlopen(req, timeout=300) as response:
                    body = json.load(response)
                answer = body["response"].strip()
                row = dict(dataset=dataset, case=key, arm=arm, model=model, digest=digests[model],
                           fingerprint=fingerprint, question=question, context=contexts[arm], answer=answer,
                           reference=reference, stop=body.get("done_reason"), seconds=body["total_duration"]/1e9,
                           **score(dataset, answer, reference, stale))
                with path.open("a") as output:
                    print(json.dumps(row), file=output)
            print(model, dataset, key, flush=True)


if __name__ == "__main__":
    main()
