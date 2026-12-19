"""Paired evaluation for Memory Architecture V2 (Section 7).

Compares S0-S6 arms:
- S0: Current question and common reader instructions only
- S1: Raw user turns ranked by semantic similarity
- S2: Exactly the same packed turns as S1, reordered chronologically
- S3: Frozen V1 structured memory
- S4: V2 preservation and formatting only
- S5: V2 temporal resolution only, with comparable V1 formatting
- S6: Complete V2 preservation and temporal resolution

S7/S8/S9 append source quotes, repeated values or byte-matched neutral padding.
Uses identical available history, speaker labels, session boundaries,
question, reader instructions, generation parameters and evidence budget.
"""
import hashlib
import json
import os
import random
import re
import sys
import time
from pathlib import Path
from urllib.request import Request, urlopen

import numpy as np

from copy import deepcopy
import uuid
from sqlalchemy import select
from sqlalchemy.engine import make_url

OUT = Path(__file__).resolve().parent
ROOT = OUT.parents[1]
sys.path.insert(0, str(ROOT/"backend"))

from app.config import settings
from app.models import ChatSession, MemoryAtom, Message, User
from app.services.extractor import MemoryExtractor
from app.services.extractor_v2 import MemoryExtractorV2
from app.services.retrieval import RetrievalEngine
from app.services.retrieval_v2 import RetrievalEngineV2
from app.services.temporal import TemporalManager
from app.services.temporal_v2 import TemporalManagerV2
from app.services.context_v2 import assemble_v2_context
from app.services.context import assemble_memory_context
from app.provider import get_llm


class IndexedVectors:
    """Per-arm in-memory index. No persistent vector cache or cross-arm candidates."""
    def __init__(self, atoms, vectors, queries):
        self.ids = [str(a.memory_id) for a in atoms]
        self.matrix = np.asarray([vectors[a.content] for a in atoms])
        self.queries = queries

    def embed(self, texts):
        return [self.queries[text] for text in texts]

    def query(self, embedding, top_k):
        if not self.ids:
            return []
        scores = self.matrix @ embedding
        return [dict(memory_id=self.ids[i], score=float(scores[i]))
                for i in np.argsort(-scores, kind="stable")[:top_k]]


MODEL = "llama3.2:3b"
BUDGET = 768


def answer(context, question):
    payload = dict(model=MODEL, stream=True,
                   prompt=f"Use current facts to answer briefly. If unavailable, answer Unknown.\nContext:\n{context}\nQuestion: {question}",
                   options=dict(temperature=0,seed=42,num_ctx=4096,num_predict=512))
    start = time.perf_counter()
    pieces = []
    first = None
    finished = False
    with urlopen(Request("http://localhost:11434/api/generate", data=json.dumps(payload).encode(),
                         headers={"Content-Type":"application/json"}),timeout=300) as response:
        for line in response:
            chunk = json.loads(line)
            if finished:
                raise RuntimeError("Extra stream records")
            if chunk.get("done"):
                if chunk.get("done_reason") != "stop":
                    raise RuntimeError("Incomplete generation")
                finished = True
            if chunk.get("error"):
                raise RuntimeError(chunk["error"])
            if chunk.get("response"):
                pieces.append(chunk["response"])
                if first is None:
                    first = time.perf_counter()-start
    text = "".join(pieces).strip()
    if not finished or not text or re.search(r"</?think", text, re.I):
        raise RuntimeError("Missing or unseparated final answer")
    return text, first, time.perf_counter()-start


def has(text, term):
    if not term:
        return False
    return bool(re.search(r"(?<!\w)"+re.escape(term)+r"(?!\w)", text, re.I))


# (extractor, temporal policy, retrieval). Use the same candidates for paired arms.
SWITCHES = {"S3": (1, 1, 1), "S4": (2, 1, 1), "S5": (1, 2, 1), "S6": (2, 2, 2)}


def raw_orders(excerpts, scores):
    chosen = []
    for i in np.argsort(-scores, kind="stable")[:8]:
        trial = chosen + [int(i)]
        if len("\n".join(excerpts[j] for j in trial).encode()) <= BUDGET:
            chosen = trial
    return {arm: [excerpts[i] for i in order]
            for arm, order in (("S1", chosen), ("S2", sorted(chosen)))}


def ingest(db, turns, candidates, temporal):
    uid = uuid.uuid4()
    db.add(User(user_id=uid, name="evaluation"))
    db.flush()
    previous_id = None
    for i, (turn, atoms) in enumerate(zip(turns, candidates, strict=True)):
        chat = ChatSession(user_id=uid, title=f"Session {i+1}")
        db.add(chat)
        db.flush()
        msg = Message(session_id=chat.session_id, role="user", content=turn)
        db.add(msg)
        db.flush()
        manager = temporal(db)
        manager.withdraw_previous(uid, turn, previous_id)
        previous_id = msg.message_id
        manager.process_atoms(uid, chat.session_id, msg.message_id, deepcopy(atoms))
    db.flush()
    active = db.scalars(select(MemoryAtom).where(
        MemoryAtom.user_id == uid, MemoryAtom.is_active.is_(True)
    ).order_by(MemoryAtom.valid_from)).all()
    return uid, active


def pack_memory(items):
    kept, block = [], ""
    for item in items:
        trial, included = assemble_memory_context(kept + [item])
        if (len(included) == len(kept)+1 and len(trial.encode()) <= BUDGET
                and "…\n" not in trial):
            kept.append(item)
            block = trial
    return block, kept


def controls(block, kept, turns):
    arms = dict.fromkeys(("S7", "S8", "S9"), block)
    for item in kept:
        atom = item["atom"]
        quote, value = atom.source_quote, atom.value
        if not quote or not value or value not in quote or not any(quote in t for t in turns):
            continue
        extras = ("Source: " + quote, "Value: " + value, "." * len(("Source: " + quote).encode()))
        if all(len((arms[k]+"\n"+extra).encode()) <= BUDGET for k, extra in zip(arms, extras)):
            for k, extra in zip(arms, extras):
                arms[k] += "\n" + extra
    return arms


def evaluate(case, *, extraction_factory=None):
    from app.database import SessionLocal
    if isinstance(case, dict):
        key, turns, question = case["id"], case["turns"], case["query"]
        expected, stale = case["expected"], case.get("stale")
    else:
        key, old_turn, new_turn, question, expected, stale = case
        turns = [old_turn, new_turn]
    llm = get_llm()
    # Every condition gets an independent user. Closing the session rolls back all inserts.
    with SessionLocal() as db:
        candidates, timings, active, contexts, ranks = {}, {}, {}, {"S0": ""}, {}
        extraction_stats = {}
        for version, extractor in enumerate((MemoryExtractor, MemoryExtractorV2), 1):
            start = time.perf_counter()
            provider = extraction_factory(llm) if extraction_factory else llm
            worker = extractor(provider)
            candidates[version] = [worker.extract(t, f"user: {turns[i-1]}" if i else "")
                                   for i, t in enumerate(turns)]
            if extraction_factory:
                extraction_stats[f"v{version}"] = provider.stats
            timings[f"extract_v{version}"] = time.perf_counter()-start

        start = time.perf_counter()
        excerpts = [f"Session {i+1}: {t}" for i, t in enumerate(turns)]
        vectors = np.asarray(llm.embed(excerpts))
        timings["raw"] = time.perf_counter()-start
        start = time.perf_counter()
        query = llm.embed([question])[0]
        embedding_time = time.perf_counter()-start
        start = time.perf_counter()
        raw = raw_orders(excerpts, vectors @ query)
        contexts.update({k: "\n".join(v) for k,v in raw.items()})
        costs = dict.fromkeys(raw, embedding_time + time.perf_counter()-start)
        costs["S0"] = 0
        for arm, (extract, temporal, retrieval) in SWITCHES.items():
            start = time.perf_counter()
            manager = TemporalManagerV2 if temporal == 2 else TemporalManager
            uid, atoms = ingest(db, turns, candidates[extract], manager)
            active[arm] = [dict(value=a.value, source_quote=a.source_quote) for a in atoms]
            texts = list(dict.fromkeys(a.content for a in atoms))
            vecs = dict(zip(texts, llm.embed(texts), strict=True)) if texts else {}
            index = IndexedVectors(atoms, vecs, {question: query})
            timings[arm] = time.perf_counter()-start
            start = time.perf_counter()
            engine = RetrievalEngineV2 if retrieval == 2 else RetrievalEngine
            items = engine(db, index, index).retrieve(uid, question, top_k=8)
            ranks[arm] = [r["atom"].value for r in items]
            if retrieval == 2:
                contexts[arm], kept = assemble_v2_context(items, question, byte_budget=BUDGET)
            else:
                contexts[arm], kept = pack_memory(items)
            costs[arm] = embedding_time + time.perf_counter()-start
            if arm == "S6":
                for k, text in controls(contexts[arm], kept, turns).items():
                    contexts[k], costs[k], ranks[k] = text, costs[arm], ranks[arm]

        results = {}
        order = list(contexts)
        random.Random(key).shuffle(order)
        generated = {}
        for arm in order:
            block, retrieval = contexts[arm], costs[arm]
            # Share one seeded generation only for byte-identical prompts in this case.
            if block not in generated:
                generated[block] = (arm, *answer(block, question))
            source, reply, first, generation = generated[block]
            results[arm] = dict(generated_by=source, answer=reply, correct=has(reply, expected) and not has(reply, stale),
                stale_mentioned=has(reply, stale), context=block, injected=has(block, expected),
                ranked_values=ranks.get(arm, []), raw_ranked=raw.get(arm, []),
                ttft_seconds=first + retrieval if first is not None else None,
                total_seconds=retrieval + generation)

        return dict(id=key, question=question, expected=expected, stale=stale, turns=turns,
                    v1_active=active["S3"], v2_active=active["S6"], active_by_arm=active,
                    switches=SWITCHES, ingestion_seconds=timings, extraction_stats=extraction_stats, results=results)


if __name__ == "__main__":
    url = make_url(os.environ["DATABASE_URL"])
    if url.database != "memory_eval_v2" or url.host not in (None, "127.0.0.1", "localhost"):
        raise SystemExit("Use a dedicated local memory_eval_v2 database")
    if settings.llm_provider != "ollama" or settings.ollama_base_url not in (
            "http://localhost:11434", "http://127.0.0.1:11434"):
        raise SystemExit("Local Ollama required")
    from tempfile import NamedTemporaryFile
    import subprocess
    folder = OUT.parent/"v2"/"local-runs"
    if folder.resolve() != folder:
        raise SystemExit("Refusing redirected output")
    subprocess.run(["git", "check-ignore", "-q", "evaluation/v2/local-runs/probe"],
                   cwd=ROOT, check=True)
    folder.mkdir(exist_ok=True)
    cases = (OUT/"cases.json").read_bytes()
    with NamedTemporaryFile(mode="w", dir=folder, delete=False, prefix="paired-",
                            suffix=".jsonl", encoding="utf8") as output:
        for case in json.loads(cases):
            result = evaluate(case)
            print(json.dumps(dict(cases_sha256=hashlib.sha256(cases).hexdigest(),
                                  **result), default=str), file=output, flush=True)
            print(case[0], flush=True)
