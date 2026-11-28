"""Run from repository root with backend/.venv/bin/python and the official MC10 JSONL path."""
import argparse
import json
from pathlib import Path
from urllib.request import Request, urlopen

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
OUT = Path(__file__).parent

def ollama(endpoint, **payload):
    request = Request("http://127.0.0.1:11434/api/" + endpoint,
                      data=json.dumps(payload).encode(), headers={"Content-Type": "application/json"})
    with urlopen(request, timeout=300) as response:
        return json.load(response)

def embed(texts):
    vectors = []
    for start in range(0, len(texts), 32):
        vectors.extend(ollama("embed", model="all-minilm", input=texts[start:start+32])["embeddings"])
    matrix = np.asarray(vectors, dtype=np.float32)
    return matrix / np.maximum(np.linalg.norm(matrix, axis=1, keepdims=True), 1e-12)

def run(path):
    raw = json.loads((ROOT / "data/locomo10.json").read_text())
    questions = {}
    with open(path) as source:
        for line in source:
            item = json.loads(line)
            questions[item["question_id"]] = {k:item[k] for k in ("question","choices","question_type","correct_choice_index")}
    result_path = OUT / "predictions.jsonl"
    done = {json.loads(line)["id"] for line in result_path.read_text().splitlines()} if result_path.exists() else set()
    for sample in raw:
        conv = sample["sample_id"]
        rows = [(f"{conv}_q{i}", qa) for i, qa in enumerate(sample["qa"]) if f"{conv}_q{i}" not in done]
        if not rows:
            continue
        corpus, ids = [], []
        for key, turns in sample["conversation"].items():
            if key.startswith("session_") and isinstance(turns, list):
                for turn in turns:
                    ids.append(turn["dia_id"])
                    corpus.append(f'{sample["conversation"][key+"_date_time"]} {turn["speaker"]}: {turn["text"]}')
        scores = embed([qa["question"] for _, qa in rows]) @ embed(corpus).T
        for (qid, qa), similarity in zip(rows, scores):
            item = questions[qid]
            assert item["question"] == qa["question"] and len(item["choices"]) == 10
            top = np.argsort(-similarity, kind="stable")[:8]
            evidence = [ids[i] for i in top]
            prompt = ("Choose one answer using the conversation excerpts. Respond with only its letter.\n"
                      + "\n".join(corpus[i] for i in top) + "\nQuestion: " + item["question"] + "\n"
                      + "\n".join(f"{chr(65+i)}. {choice}" for i,choice in enumerate(item["choices"])))
            reply = ollama("generate", model="llama3.2:3b", prompt=prompt, stream=False,
                           options={"temperature":0,"seed":42,"num_predict":4},
                           format={"type":"string","enum":list("ABCDEFGHIJ")})["response"].strip().strip('"')
            pred = ord(reply)-65 if reply in list("ABCDEFGHIJ") else None
            record = dict(id=qid, type=item["question_type"], gold=item["correct_choice_index"],
                          prediction=pred, retrieved=evidence, evidence=qa.get("evidence",[]))
            with result_path.open("a") as output:
                print(json.dumps(record), file=output)
        print(conv, "complete", flush=True)

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("questions")
    run(parser.parse_args().questions)
