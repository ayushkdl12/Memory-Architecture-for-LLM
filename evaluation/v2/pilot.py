"""Frozen reader pilot only. Each fixture describes one changing single-valued slot."""
import argparse
from http.client import HTTPException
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


def add_modes(parser):
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--direct", dest="think", action="store_false",
                       help="Disable thinking and keep the 512-token limit")
    group.add_argument("--reasoning", dest="think", action="store_true",
                       help="Enable thinking with 2048 output tokens for supporting models")
    parser.set_defaults(think=None)


def options(think):
    return dict(OPTIONS, num_predict=2048) if think is True else OPTIONS


def run_folder(root, think):
    folder = root.resolve() / "local-runs"
    if think is not None:
        folder = folder / ("reasoning" if think else "direct")
    if folder.resolve() != folder:
        raise RuntimeError("Refusing redirected run directory")
    return folder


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


def read(model, question, context, api=request, *, think=None):
    prompt = ("Use current facts to answer briefly. If unavailable, answer Unknown.\n"
              f"Context:\n{context}\nQuestion: {question}")
    start = time.monotonic()
    payload = dict(model=model, prompt=prompt, stream=False, options=options(think))
    if think is not None:
        payload["think"] = think
    result = api("generate", payload)
    if not isinstance(result, dict) or not isinstance(result.get("response"), str):
        raise RuntimeError("Malformed model response")
    if result.get("done_reason") == "length":
        raise RuntimeError("Output token limit reached")
    answer = result["response"].strip()
    # Older local templates may emit one balanced leading reasoning block.
    # Never persist it or guess the boundary of a malformed block.
    if answer.lower().startswith("<think>") and answer.lower().count("<think>") == 1:
        answer = re.sub(r"^<think>.*?</think>\s*", "", answer, count=1, flags=re.I | re.S)
    if (not result.get("done") or result.get("done_reason") != "stop"
            or not answer or re.search(r"</?think", answer, re.I)):
        raise RuntimeError("Incomplete or unseparated model output")
    return dict(answer=answer, seconds=time.monotonic()-start,
                prompt_tokens=result.get("prompt_eval_count"), finish="stop")


def batch(tags, info, execute):
    candidates = {m["tag"]: m for m in info["models"] if m["reader_candidate"]}
    if not tags or any(tag not in candidates for tag in tags):
        raise SystemExit("All requested tags must be installed local completion models")
    failures = 0
    models = list(dict.fromkeys(tags))
    for i, tag in enumerate(models, 1):
        print(f"Reader {i}/{len(models)}", flush=True)
        try:
            execute(candidates[tag], info)
        except (RuntimeError, HTTPException, OSError, json.JSONDecodeError) as exc:
            failures += 1
            print(f"Incomplete reader {i} ({type(exc).__name__})", flush=True)
    print(f"Completed {len(models)-failures}/{len(models)} readers.")
    if failures:
        raise SystemExit(1)


def run():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", required=True, action="append",
                        help="Repeat for each verified offline reader")
    add_modes(parser)
    args = parser.parse_args()
    info = preflight()
    info["think"] = args.think
    batch(args.model, info, execute_reader)


def saved_prefix(folder, header, sequence):
    """Reuse one matching, valid prefix. Do not merge retries or select by score."""
    from .status import check

    best = []
    for path in sorted(folder.glob("pilot-*.jsonl")):
        state = check(path, set(sequence), header["data_sha256"])
        if state not in {"complete", "partial"}:
            continue
        first, *rows = map(json.loads, path.read_bytes().splitlines())
        if first != header:
            continue
        if state == "complete":
            return None
        if len(rows) > len(best) and [(r["case"], r["arm"]) for r in rows] == sequence[:len(rows)]:
            best = rows
    return best


def execute_reader(candidate, info):
    model = candidate["tag"]
    if candidate not in inventory(request)["models"]:
        raise RuntimeError("Model inventory changed")
    data = DATA.read_bytes()
    cases = [json.loads(line) for line in data.splitlines()]
    pairs = [(row, prepare(row)) for row in cases]
    rng = random.Random(42)
    think = info.get("think")
    folder = run_folder(ROOT, think)
    folder.mkdir(exist_ok=True)
    jobs = []
    for row, arms in pairs:
        order = list(arms)
        rng.shuffle(order)
        jobs.extend((row, arm, arms[arm]) for arm in order)
    header = dict(commit=info["commit"], model=candidate, options=options(think),
                  version=info["version"], think=info.get("think"),
                  runner_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
                  data_sha256=hashlib.sha256(data).hexdigest(), cases=len(cases))
    prefix = saved_prefix(folder, header, [(r["id"], arm) for r, arm, _ in jobs])
    if prefix is None:
        print("Matching reader already complete.")
        return
    with NamedTemporaryFile(mode="w", dir=folder, prefix="pilot-",
                            suffix=".jsonl", delete=False, encoding="utf8") as out:
        def save(record):
            print(json.dumps(record), file=out, flush=True)
        save(header)
        for record in prefix:
            save(record)
        for row, arm, context in jobs[len(prefix):]:
            try:
                response = read(model, row["question"], context, think=info.get("think"))
            except (RuntimeError, HTTPException, OSError, json.JSONDecodeError) as exc:
                reason = str(exc) if isinstance(exc, RuntimeError) else type(exc).__name__
                print(f"Stopped on {arm}: {reason}", flush=True)
                raise
            answer = response["answer"].casefold()
            save(dict(case=row["id"], arm=arm, **response,
                      expected_mentioned=row["expected"].casefold() in answer,
                      stale_mentioned=row["stale"].casefold() in answer))
        if candidate not in inventory(request)["models"]:
            raise RuntimeError("Model inventory changed")
        save(dict(complete=True))
    print(f"Completed {len(pairs)} cases, four arms per case. Results remain local.")


if __name__ == "__main__":
    run()
