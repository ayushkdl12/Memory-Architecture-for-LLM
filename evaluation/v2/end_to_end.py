"""LongMemEval S multi-session replay through extraction, temporal writes and QA.

Run from the project root with python -m evaluation.v2.end_to_end.
Repeat to resume, or add --report to verify the completed run.
"""
import argparse
from collections import Counter
from datetime import datetime, timedelta, timezone
import random
import subprocess
import time
from types import ModuleType
from unittest.mock import patch
from uuid import uuid4

from .development import ROOT, EXTRACTION_OPTIONS, save
from .full_history import ARMS, DATA, summarize
from .longmem_replay import digest, prepare, read
from .compact_extraction import CachedModel, LIMITS

BASE = "a58495a90c2791252a04c7f4bfc1f0607d1edccb"


def previous():
    """Pin the prior V2 ranker and renderer. Check that shared code is unchanged."""
    services = "backend/app/services/"
    diff = subprocess.check_output(["git", "diff", "--name-only", BASE, "HEAD", "--", "backend/app"],
                                   cwd=ROOT.parents[1], text=True).splitlines()
    allowed = {services + f + ".py" for f in ("multi_session", "context_v2", "retrieval_v2")}
    if set(diff) - allowed:
        raise RuntimeError("Shared backend changed since baseline")
    modules = []
    for name in ("retrieval_v2", "context_v2"):
        path = services + name + ".py"
        code = subprocess.check_output(["git", "show", BASE + ":" + path], cwd=ROOT)
        mod = ModuleType("app.services.previous_" + name)
        mod.__package__ = "app.services"
        exec(compile(code, path, "exec"), mod.__dict__)
        modules.append(mod)
    return modules[0].RetrievalEngineV2, modules[1].assemble_v2_context


def timestamp(date):
    parts = date.split()
    return datetime.strptime(parts[0] + " " + parts[-1], "%Y/%m/%d %H:%M").replace(tzinfo=timezone.utc)


def timeline(dates, sessions):
    """No support IDs, references, annotations, or future turns in extraction."""
    for idx, (date, turns) in sorted(enumerate(zip(dates, sessions, strict=True)),
                                     key=lambda x: timestamp(x[1][0])):
        prior = []
        for offset, turn in enumerate(turns):
            role, text = turn["role"], turn["content"]
            if role not in ("assistant", "user"):
                raise ValueError("Unexpected role")
            if role == "user":
                yield idx, timestamp(date) + timedelta(microseconds=offset), text, "\n".join(prior[-6:])
            prior.append(f"{role}: {text}")


def clock(when):
    class ReplayTime(datetime):
        @classmethod
        def now(cls, tz=None):
            return when.astimezone(tz) if tz else when.replace(tzinfo=None)
    return ReplayTime


def extract(turns, model, v1):
    from app.services import extractor, extractor_v2
    module = extractor if v1 else extractor_v2
    worker = extractor.MemoryExtractor(model) if v1 else extractor_v2.MemoryExtractorV2(model)
    result = []
    for n, (idx, when, text, context) in enumerate(turns, 1):
        model.begin_turn(text, module.is_question)
        with patch.object(module, "datetime", clock(when)):
            atoms = worker.extract(text, context)
        if model.failure:
            raise RuntimeError("Extraction provider failure") from model.failure
        result.append((idx, when, text, atoms))
        if n % 25 == 0:
            print("Extracted", n, "/", len(turns), "calls", model.stats["calls"],
                  "cutoffs", model.stats["cutoffs"], "recovered", model.stats["recovered"], flush=True)
    return result


def ingest(db, events, v1):
    from evaluation.grounding import experiment_v2 as e
    uid = uuid4()
    db.add(e.User(user_id=uid, name="history replay"))
    db.flush()
    sessions, prior = {}, {}
    for idx, when, text, atoms in events:
        if idx not in sessions:
            sessions[idx] = uuid4()
            db.add(e.ChatSession(session_id=sessions[idx], user_id=uid, title="history", created_at=when))
            db.flush()
        sid = sessions[idx]
        msg = e.Message(session_id=sid, role="user", content=text, created_at=when)
        db.add(msg)
        db.flush()
        manager = e.TemporalManager(db) if v1 else e.TemporalManagerV2(db, now=when)
        manager.withdraw_previous(uid, text, prior.get(idx))
        prior[idx] = msg.message_id
        changes = manager.process_atoms(uid, sid, msg.message_id, atoms)
        if v1:  # V1 inserts using wall time and has no clock argument.
            for change in changes:
                if change.action in ("INSERT", "UPDATE_NEW"):
                    db.get(e.MemoryAtom, change.memory_id).valid_from = when
            db.flush()
    return uid, {sid: idx for idx, sid in sessions.items()}


def evaluate(name, old, model, turns, question, now):
    from evaluation.grounding import experiment_v2 as e
    from app.database import SessionLocal
    from app.services import retrieval

    v1 = name == "V1"
    started_at = time.monotonic()
    from .extraction_checkpoint import cached_extract
    events = cached_extract(turns, model, v1, extract)
    with SessionLocal() as db:  # per-arm rollback, no production writes
        uid, sessions = ingest(db, events, v1)
        atom = e.MemoryAtom
        active = list(db.scalars(e.select(atom).where(
            atom.user_id == uid, atom.is_active.is_(True),
            (atom.expires_at.is_(None)) | (atom.expires_at > now),
        ).order_by(atom.valid_from, atom.content)))
        texts = list(dict.fromkeys(a.content for a in active))
        vectors = {}
        for start in range(0, len(texts), 32):
            batch = texts[start:start+32]
            vectors.update(zip(batch, model.llm.embed(batch), strict=True))
        index = e.IndexedVectors(active, vectors, {question: model.llm.embed([question])[0]})
        if v1:
            with patch.object(retrieval, "datetime", clock(now)):
                items = e.RetrievalEngine(db, index, index).retrieve(uid, question, top_k=8)
            block, kept = e.pack_memory(items)
        else:
            engine, render = old if name == "Previous" else (e.RetrievalEngineV2, e.assemble_v2_context)
            items = engine(db, index, index, now=now).retrieve(uid, question, top_k=8)
            block, kept = render(items, question, byte_budget=e.BUDGET)
        record = dict(context=block, sessions=[sessions[r["atom"].session_id] for r in kept],
                      active=len(active), turns=len(events), stats=dict(model.stats),
                      extracted=sum(len(row[3]) for row in events))
    record["answer"] = e.answer(block, question)[0]
    record["seconds"] = round(time.monotonic() - started_at, 2)
    return record


def run_arm(name, old, llm, cache, turns, question, now):
    from urllib.error import URLError
    import httpx

    for delay in (15, 60, 300, None):
        try:
            return evaluate(name, old, CachedModel(llm, cache), turns, question, now)
        except Exception as exc:
            cause = exc.__cause__ or exc
            if delay is None or not isinstance(cause, (httpx.HTTPError, URLError, TimeoutError)):
                raise
            print("Retrying local model in", delay, "seconds", flush=True)
            time.sleep(delay)


def report(pairs, seen):
    result = {}
    for label, subset in (("all", pairs), ("outside_pilot_and_60",
                                           [p for p in pairs if p[0]["question_id"] not in seen])):
        if subset:
            result[label] = dict(n=len(subset), **summarize(subset))
    stats = Counter()
    for _, records in pairs:
        for row in records.values():
            stats.update(row["stats"])
    result["model"] = dict(stats)
    result["arm_seconds"] = {a: round(sum(r[a].get("seconds", 0) for _, r in pairs), 2)
                             for a in ARMS}
    result["user_turns"] = sum(r["V1"]["turns"] for _, r in pairs)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", action="store_true")
    args = parser.parse_args()
    root = ROOT / "local-runs"
    data = root / "longmemeval_s_cleaned.json"
    if digest(data) != DATA:
        raise ValueError("Unexpected dataset")
    questions = [q for q in read(data) if q["question_type"] == "multi-session"]
    random.Random(42).shuffle(questions)
    ids = [q["question_id"] for q in questions]
    if len(ids) != 133 or len(set(ids)) != len(ids):
        raise ValueError("Unexpected question set")
    baseline = read(root / "external1219" / "manifest.json")
    seen = set(baseline["ids"]) | set(read(root / "fresh1219" / "manifest.json")["ids"])
    seen.update(c["id"] for c in read(ROOT.parents[1]/"frontend/public/longmemeval-pilot.json")["cases"])
    commit, llm = prepare(baseline)
    old = previous()
    out = root / ("e2e-" + commit[:10])
    cache = out / "requests"
    if cache.resolve() != cache:
        raise ValueError("Redirected output")
    manifest = dict(commit=commit, previous=BASE, dataset=DATA, ids=ids, options=EXTRACTION_OPTIONS, limits=[list(x) for x in LIMITS],
                    models=baseline["models"], overlap=sorted(set(ids) & seen))
    if not args.report:
        out.mkdir(exist_ok=True)
        if not any(out.iterdir()):
            save(out/"manifest.json", manifest)
        cache.mkdir(exist_ok=True)
    if read(out/"manifest.json") != manifest:
        raise ValueError("Run mismatch")
    pairs = []
    for i, q in enumerate(questions):
        records = {}
        turns = list(timeline(q["haystack_dates"], q["haystack_sessions"]))
        for name in ARMS:
            path = out / f"case-{i:03d}-{name}.json"
            if not path.exists() and not args.report:
                print("Case", i+1, "of", len(ids), name, len(turns), "user turns", flush=True)
                record = run_arm(name, old, llm, cache, turns, q["question"],
                                 timestamp(q["question_date"]))
                save(path, dict(id=ids[i], arm=name, result=record))
            row = read(path)
            if row["id"] != ids[i] or row["arm"] != name or row["result"]["turns"] != len(turns):
                raise ValueError("Checkpoint mismatch")
            records[name] = row["result"]
        pairs.append((q, records))
        if not args.report:
            save(out/"progress.json", report(pairs, seen))
            print("Paired", len(pairs), "/", len(ids), flush=True)
    final = report(pairs, seen)
    if not args.report:
        save(out/"summary.json", final)
    if read(out/"summary.json") != final:
        raise ValueError("Score mismatch")
    for label, scores in final.items():
        print(label, scores)
    print("VERIFIED", len(pairs), out.name)


if __name__ == "__main__":
    main()
