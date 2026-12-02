"""Matched free-response evaluation using rollback-only conversations in a dedicated DB."""
import hashlib
import json
import os
import random
import re
import sys
import time
from pathlib import Path
from urllib.request import urlopen

OUT = Path(__file__).resolve().parent
ROOT = OUT.parents[1]
if "memory_eval_followup" not in os.environ.get("DATABASE_URL", "").split("/")[-1]:
    raise SystemExit("Set DATABASE_URL to a dedicated memory_eval_followup database")
sys.path[:0] = [str(ROOT/"evaluation/synthetic"), str(ROOT/"evaluation/locomo"), str(ROOT/"backend")]
from experiment import (ChatSession, IndexedVectors, MemoryAtom, MemoryExtractor, Message,
                        RetrievalEngine, SessionLocal, TemporalManager, assemble_memory_context,
                        embed, get_llm, ollama, select, settings)

ARMS = ("none", "vector", "architecture")
MODEL = "llama3.2:3b"
PROMPT = ("Respond briefly and professionally to the request. Use the most recent relevant facts. "
          "If a requested personal fact is missing, answer exactly Unknown. "
          "For writing requests, provide a usable draft.\nContext:\n{}\nRequest: {}")
CASES = OUT / "cases.json"


def score(kind, answer, case):
    words = lambda s: " ".join(re.findall(r"\w+", s.casefold()))
    value = " " + words(answer) + " "
    if kind == "unknown":
        return words(answer) == "unknown"
    if kind in ("recall", "current"):
        refs = case[kind][1:]
        return " " + words(refs[0]) + " " in value and all(
            " " + words(stale) + " " not in value for stale in refs[1:])
    return None


def evaluate(case):
    from app.demo import get_or_create_demo_user
    rng = random.Random(case["id"])
    with SessionLocal() as db:
        if db.scalar(select(ChatSession).limit(1)) or db.scalar(select(MemoryAtom).limit(1)):
            raise ValueError("Evaluation database must contain no sessions or atoms")
        uid = get_or_create_demo_user(db).user_id
        start = time.perf_counter()
        turns = [f"Session {i}: {turn}" for i, turn in enumerate(case["sessions"], 1)]
        raw_vectors = embed(turns)
        vector_ingest = time.perf_counter() - start
        start = time.perf_counter()
        extractor = MemoryExtractor(get_llm())
        for i, turn in enumerate(case["sessions"], 1):
            chat = ChatSession(user_id=uid, title=f"Session {i}")
            db.add(chat)
            db.flush()
            message = Message(session_id=chat.session_id, role="user", content=turn)
            db.add(message)
            db.flush()
            atoms = extractor.extract(turn, "")
            TemporalManager(db).process_atoms(uid, chat.session_id, message.message_id, atoms)
        active = db.scalars(select(MemoryAtom).where(MemoryAtom.is_active.is_(True))).all()
        texts = list(dict.fromkeys(a.content for a in active))
        vectors = dict(zip(texts, embed(texts))) if texts else {}
        arch_ingest = time.perf_counter() - start
        results = []
        for kind in ("current", "recall", "unknown", "initiative", "neutral"):
            question = case[kind][0] if isinstance(case[kind], list) else case[kind]
            order = list(ARMS)
            rng.shuffle(order)
            for arm in order:
                with db.begin_nested() as savepoint:
                    start = time.perf_counter()
                    context = ""
                    if arm != "none":
                        query = embed([question])[0]
                        if arm == "vector":
                            ranks = (raw_vectors @ query).argsort(kind="stable")[::-1][:8]
                            context = "\n".join(turns[i] for i in ranks)
                        else:
                            index = IndexedVectors(active, vectors, {question: query})
                            context, _ = assemble_memory_context(RetrievalEngine(db,index,index).retrieve(uid, question))
                    # Shared byte ceiling conservatively upper-bounds byte-BPE context tokens.
                    context = context.encode()[:768].decode(errors="ignore")
                    reply = ollama("generate", model=MODEL, prompt=PROMPT.format(context, question),
                                   stream=False, options={"temperature":0,"seed":42,"num_ctx":2048,"num_predict":96})
                    elapsed = time.perf_counter() - start
                    savepoint.rollback()
                answer = reply["response"].strip()
                results.append(dict(kind=kind, arm=arm, question=question, answer=answer, context=context,
                                    correct=score(kind, answer, case), seconds=elapsed,
                                    prompt_tokens=reply.get("prompt_eval_count")))
        return dict(id=case["id"], ingestion_seconds=dict(vector=vector_ingest,architecture=arch_ingest),
                    active_atoms=len(active),results=results)


if __name__ == "__main__":
    with urlopen("http://127.0.0.1:11434/api/tags") as response:
        digests = {m["name"]: m["digest"] for m in json.load(response)["models"]}
    if settings.llm_provider != "ollama" or settings.ollama_chat_model != MODEL:
        raise ValueError("Use the matching local Ollama extractor")
    protocol = dict(cases_sha256=hashlib.sha256(CASES.read_bytes()).hexdigest(),
                    runner_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
                    models={name:digests[name] for name in (MODEL,"all-minilm:latest")})
    dest = OUT/"responses.jsonl"
    completed = set()
    if dest.exists():
        for line in dest.read_text().splitlines():
            row = json.loads(line)
            if row["protocol"] != protocol:
                raise ValueError("Cached run used different inputs")
            completed.add(row["id"])
    for case in json.loads(CASES.read_text()):
        if case["id"] not in completed:
            result = evaluate(case)
            with dest.open("a") as stream:
                print(json.dumps(dict(protocol=protocol, **result)), file=stream)
            print(case["id"], "complete", flush=True)
