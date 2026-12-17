"""Frozen reader pilot only. Each fixture describes one changing single-valued slot."""
import argparse
import hashlib
import json
from pathlib import Path
import random
import re
import time
from tempfile import NamedTemporaryFile

from .desktop_check import inventory, request, main as preflight
from .evidence import Event, pack

ROOT = Path(__file__).resolve().parent
DATA = ROOT.parent / "grounding" / "results.jsonl"
OPTIONS = dict(seed=42, temperature=0, num_ctx=4096, num_predict=512)


def contexts(turns, active, vector, structured):
    events = []
    for i, turn in enumerate(turns):
        values = {a["value"] for a in active if a["source_quote"]
                  and a["source_quote"] in turn and a["value"]
                  and a["value"] in a["source_quote"]}
        if len(values) != 1:
            raise ValueError("Ambiguous or unsupported single-slot fixture")
        value = values.pop()
        changed = re.search(r"\b(now|replacement|has moved|has changed|actually)\b", turn, re.I)
        operation = "UPDATE" if i and changed else "ADD"
        events.append(Event("speaker", "self", "fixture", "value", value,
                            f"Session {i+1}", operation))
    text, omitted = pack(events, "speaker", {"value"})
    arms = {"vector": vector, "v1": structured, "v2_single_slot": text,
            "chronological": "\n".join(f"Session {i+1}: {t}" for i, t in enumerate(turns))}
    if omitted or any(len(c.encode()) > 768 for c in arms.values()):
        raise ValueError("Evidence budget exceeded")
    return arms


def prepare(row):
    saved = row["results"]
    return contexts(row["turns"], row["active"], saved["raw"]["context"],
                    saved["atoms"]["context"])


def read(model, question, context, api=request):
    prompt = ("Use current facts to answer briefly. If unavailable, answer Unknown.\n"
              f"Context:\n{context}\nQuestion: {question}")
    start = time.monotonic()
    result = api("generate", dict(model=model, prompt=prompt, stream=False, options=OPTIONS))
    answer = result.get("response", "").strip()
    if (not result.get("done") or result.get("done_reason") != "stop"
            or not answer or re.search(r"</?think", answer, re.I)):
        raise RuntimeError("Incomplete or unseparated model output")
    return dict(answer=answer, seconds=time.monotonic()-start,
                prompt_tokens=result.get("prompt_eval_count"), finish="stop")


def run():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", required=True)
    model = parser.parse_args().model
    preflight()
    info = inventory(request)
    candidate = next((m for m in info["models"] if m["tag"] == model
                      and m["reader_candidate"]), None)
    if not candidate:
        raise SystemExit("Choose an installed local completion tag")
    data = DATA.read_bytes()
    cases = [json.loads(line) for line in data.splitlines()]
    pairs = [(row, prepare(row)) for row in cases]
    rng = random.Random(42)
    with NamedTemporaryFile(mode="w", dir=ROOT/"local-runs", prefix="pilot-",
                            suffix=".jsonl", delete=False, encoding="utf8") as out:
        def save(record):
            print(json.dumps(record), file=out, flush=True)
        save(dict(model=candidate, options=OPTIONS, version=info["version"],
                  data_sha256=hashlib.sha256(data).hexdigest(), cases=len(cases)))
        for row, arms in pairs:
            order = list(arms)
            rng.shuffle(order)
            for arm in order:
                response = read(model, row["question"], arms[arm])
                answer = response["answer"].casefold()
                save(dict(case=row["id"], arm=arm, **response,
                          expected_mentioned=row["expected"].casefold() in answer,
                          stale_mentioned=row["stale"].casefold() in answer))
        save(dict(complete=True))
    print(f"Completed {len(pairs)} cases, four arms per case. Results remain local.")


if __name__ == "__main__":
    run()
