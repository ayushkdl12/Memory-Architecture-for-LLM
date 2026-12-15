"""Phase 3B.3: Fair four-condition runner (stateless, vector, memory, memory_quotes).

Enforces:
- Identical histories, timestamps, user identity, session order, questions, and decoding
- Real session boundaries by default (optional --cross-session-withdrawal condition)
- Frozen structured ingestion and ranking shared between memory and memory_quotes
- Strict 768 UTF-8 byte ceiling (complete units only, omissions logged)
- Matched-item sensitivity check when quotes displace Arm C atoms
- Private trace output separate from public predictions
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import random
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import requests

ROOT = Path(__file__).resolve().parents[2]
BYTE_CEILING = 768
ARMS = ("stateless", "vector", "memory", "memory_quotes")
READER_HEADER = (
    "Answer the question briefly using only the supplied context. "
    "If the answer is absent, reply Unknown.\n"
)


def _require_isolated_db() -> str:
    db_url = os.getenv("DATABASE_URL", "")
    db_name = db_url.split("/")[-1]
    if not db_name.startswith("memory_phase3b_"):
        raise SystemExit(
            f"Refusing to run on non-isolated database '{db_name}'. "
            "Set DATABASE_URL to a dedicated memory_phase3b_* database."
        )
    return db_name


def normalize_turns(case: dict) -> list[dict]:
    """Normalize string or dict turns into {turn_id, session_id, speaker, timestamp, content}."""
    out = []
    for idx, t in enumerate(case["turns"]):
        if isinstance(t, str):
            out.append({
                "turn_id": f"t{idx}",
                "session_id": "s0" if case.get("single_session") else f"s{idx}",
                "speaker": "user",
                "timestamp": None,
                "content": t,
            })
        else:
            out.append({
                "turn_id": str(t.get("turn_id", f"t{idx}")),
                "session_id": str(t.get("session_id", f"s{idx}")),
                "speaker": str(t.get("speaker", "user")),
                "timestamp": t.get("timestamp"),
                "content": str(t["content"]),
            })
    return out


def pack_utf8_units(units: list[tuple[str, str]], *, byte_ceiling: int = BYTE_CEILING,
                   wrap_memory_tags: bool = True) -> dict:
    """Pack complete (unit_id, text) units under a strict UTF-8 byte ceiling."""
    opening = "<memory context>\n" if wrap_memory_tags else ""
    closing = "\n</memory context>" if wrap_memory_tags else ""
    overhead = len(opening.encode("utf-8")) + len(closing.encode("utf-8"))
    remaining = byte_ceiling - overhead

    included_ids: list[str] = []
    omitted_ids: list[str] = []
    lines: list[str] = []

    for uid, text in units:
        line_bytes = len(text.encode("utf-8")) + (1 if lines else 0)
        if line_bytes <= remaining:
            lines.append(text)
            included_ids.append(uid)
            remaining -= line_bytes
        else:
            omitted_ids.append(uid)

    if not lines:
        return {"context": "", "bytes": 0, "included_ids": [], "omitted_ids": omitted_ids}
    rendered = f"{opening}" + "\n".join(lines) + f"{closing}"
    return {
        "context": rendered,
        "bytes": len(rendered.encode("utf-8")),
        "included_ids": included_ids,
        "omitted_ids": omitted_ids,
    }


def format_atom_base(item: dict) -> str:
    """Base serialization shared identically by Arm C and Arm D."""
    backend_dir = str(ROOT / "backend")
    if backend_dir not in sys.path:
        sys.path.insert(0, backend_dir)
    from app.services.context import _date, direct_statement

    atom = item["atom"]
    if item.get("direct_lookup") and atom.is_confirmed:
        return direct_statement(atom.content)
    flag = "" if atom.is_confirmed else " (unconfirmed)"
    return f"[{atom.memory_type.title()}|{atom.priority}]{flag} (since {_date(atom.valid_from)}): {atom.content}"


def build_arm_contexts(ranked_atoms: list[dict], vector_turns: list[dict],
                       msg_by_id: dict[Any, dict], byte_ceiling: int = BYTE_CEILING) -> dict:
    """Construct all 4 arm contexts + matched-item sensitivity check under the 768-byte ceiling."""
    # Arm A: stateless
    ctx_a = {"context": "", "bytes": 0, "included_ids": [], "omitted_ids": []}

    # Arm B: top-8 cosine-ranked original turns with speaker & timestamp preserved
    turn_units = []
    for t in vector_turns[:8]:
        ts = t["timestamp"] or "unknown"
        turn_units.append((t["turn_id"], f"[{t['speaker']} | {ts}] {t['content']}"))
    ctx_b = pack_utf8_units(turn_units, byte_ceiling=byte_ceiling, wrap_memory_tags=False)

    # Arm C: ranked active structured atoms (production base serialization)
    c_units = [(str(item["atom"].memory_id), format_atom_base(item)) for item in ranked_atoms]
    ctx_c = pack_utf8_units(c_units, byte_ceiling=byte_ceiling, wrap_memory_tags=True)

    # Arm D: exact same ranked atoms as C, each with its own source_quote joined by (memory_id, source_message_id)
    d_units = []
    absent_quotes = []
    for item in ranked_atoms:
        atom = item["atom"]
        aid = str(atom.memory_id)
        base = format_atom_base(item)
        src_msg = msg_by_id.get(atom.source_message_id)
        quote = atom.source_quote
        if not quote or src_msg is None:
            absent_quotes.append(aid)
            d_units.append((aid, f"{base} [source: unavailable]"))
        else:
            d_units.append((aid, f"{base} [source: {quote}]"))
    ctx_d = pack_utf8_units(d_units, byte_ceiling=byte_ceiling, wrap_memory_tags=True)

    displaced = [aid for aid in ctx_c["included_ids"] if aid not in set(ctx_d["included_ids"])]
    matched_c = None
    if displaced:
        d_set = set(ctx_d["included_ids"])
        matched_units = [(uid, txt) for uid, txt in c_units if uid in d_set]
        matched_c = pack_utf8_units(matched_units, byte_ceiling=byte_ceiling, wrap_memory_tags=True)

    return {
        "stateless": ctx_a,
        "vector": ctx_b,
        "memory": ctx_c,
        "memory_quotes": ctx_d,
        "absent_quotes": absent_quotes,
        "displaced_by_quotes": displaced,
        "matched_c": matched_c,
    }


def generate_ollama_timed(question: str, context: str, *, model: str = "llama3.2:3b",
                          seed: int = 42, num_predict: int = 30,
                          base_url: str = "http://localhost:11434",
                          think: bool | None = None,
                          request_timeout: int = 120) -> dict:
    """Call Ollama /api/generate with streaming to capture first-token and total latency.

    ``think`` is only sent when set: reasoning readers (DeepSeek-R1, Qwen3)
    otherwise spend the whole ``num_predict`` budget on hidden reasoning and
    return an empty final answer. ``request_timeout`` bounds a single
    generation; large models on a busy GPU need far more than the default.
    """
    prompt = READER_HEADER + context + "\nQuestion: " + question
    t0 = time.perf_counter()
    ttft_ms = None
    chunks: list[str] = []
    prompt_tokens = None
    eval_tokens = None
    try:
        payload = {
            "model": model,
            "prompt": prompt,
            "stream": True,
            "options": {"temperature": 0, "seed": seed, "num_predict": num_predict},
        }
        if think is not None:
            payload["think"] = think
        resp = requests.post(
            f"{base_url.rstrip('/')}/api/generate",
            json=payload,
            stream=True,
            timeout=request_timeout,
        )
        resp.raise_for_status()
        complete = False
        for raw_line in resp.iter_lines():
            if not raw_line:
                continue
            part = json.loads(raw_line)
            if part.get("error"):
                raise RuntimeError(part["error"])
            if part.get("response"):
                if ttft_ms is None:
                    ttft_ms = (time.perf_counter() - t0) * 1000.0
                chunks.append(part["response"])
            if part.get("done"):
                complete = True
                prompt_tokens = part.get("prompt_eval_count")
                eval_tokens = part.get("eval_count")
        if not complete or not "".join(chunks).strip():
            raise ValueError("Incomplete or empty reader stream")
        total_ms = (time.perf_counter() - t0) * 1000.0
        return {
            "answer": "".join(chunks).strip(),
            "generation_ms": round(total_ms, 2),
            "first_token_ms": round(ttft_ms, 2) if ttft_ms is not None else None,
            "prompt_tokens": prompt_tokens,
            "eval_tokens": eval_tokens,
            "api_error": None,
        }
    except Exception as exc:
        return {
            "answer": "",
            "generation_ms": round((time.perf_counter() - t0) * 1000.0, 2),
            "first_token_ms": None,
            "prompt_tokens": None,
            "eval_tokens": None,
            "api_error": str(exc),
        }


def run_case(case: dict, *, seed: int = 42, cross_session_withdrawal: bool = False,
             model: str = "llama3.2:3b", byte_ceiling: int = BYTE_CEILING,
             num_predict: int = 30, think: bool | None = None,
             request_timeout: int = 120) -> tuple[dict, dict]:
    """Run one conversation through isolated structured ingestion and all 4 arms."""
    sys.path[:0] = [str(ROOT / "evaluation" / "locomo"), str(ROOT / "backend")]
    from run import embed
    from replay import IndexedVectors
    from app.database import SessionLocal
    from app.demo import get_or_create_demo_user
    from app.models import ChatSession, MemoryAtom, Message
    from app.provider import get_llm
    from app.services.extractor import MemoryExtractor
    from app.services.retrieval import RetrievalEngine
    from app.services.temporal import TemporalManager
    from sqlalchemy import select

    turns = normalize_turns(case)
    with SessionLocal() as db:
        user = get_or_create_demo_user(db)
        if db.scalar(select(MemoryAtom).where(MemoryAtom.user_id == user.user_id).limit(1)):
            raise RuntimeError("Database is not empty; use a fresh isolated memory_phase3b_* DB")

        llm = get_llm()

        class CountingClient:
            calls = 0

            def complete_json(self, *args, **kwargs):
                self.calls += 1
                return llm.complete_json(*args, **kwargs)

        client = CountingClient()
        extractor = MemoryExtractor(client)
        manager = TemporalManager(db)
        session_map: dict[str, ChatSession] = {}
        last_msg_by_session: dict[str, Any] = {}
        previous_global_id = None
        msg_by_id: dict[Any, dict] = {}
        ingestion_traces = []
        ingest_t0 = time.perf_counter()

        for t in turns:
            if t["speaker"].lower() != "user":
                continue
            sid_key = t["session_id"]
            if sid_key not in session_map:
                cs = ChatSession(user_id=user.user_id, title=f"Phase3B {sid_key}")
                db.add(cs)
                db.flush()
                session_map[sid_key] = cs
            cs = session_map[sid_key]
            msg = Message(session_id=cs.session_id, role="user", content=t["content"])
            db.add(msg)
            db.flush()
            msg_by_id[msg.message_id] = t

            t_ext0 = time.perf_counter()
            client.calls = 0
            atoms = extractor.extract(t["content"], "")
            ext_ms = (time.perf_counter() - t_ext0) * 1000.0
            route = "llm_or_mixed" if client.calls else "rules_only"

            prev_id = previous_global_id if cross_session_withdrawal else last_msg_by_session.get(sid_key)
            withdrawn_id = manager.withdraw_previous(user.user_id, t["content"], prev_id)
            created = manager.process_atoms(user.user_id, cs.session_id, msg.message_id, atoms)
            last_msg_by_session[sid_key] = msg.message_id
            previous_global_id = msg.message_id

            ingestion_traces.append({
                "turn_id": t["turn_id"],
                "session_id": sid_key,
                "speaker": t["speaker"],
                "route": route,
                "accepted_atoms": len(atoms),
                "withdrawn_memory_id": str(withdrawn_id) if withdrawn_id else None,
                "lifecycle": [{"memory_id": str(c.memory_id), "action": c.action,
                               "closed_memory_id": str(c.closed_memory_id) if c.closed_memory_id else None}
                              for c in created],
                "extraction_ms": round(ext_ms, 2),
            })

        ingest_ms = (time.perf_counter() - ingest_t0) * 1000.0
        all_atoms = db.scalars(select(MemoryAtom).where(MemoryAtom.user_id == user.user_id)).all()
        active = [a for a in all_atoms if a.is_active]

        q = case["query"]
        ret_t0 = time.perf_counter()
        turn_texts = [t["content"] for t in turns]
        texts = list(dict.fromkeys([q, *turn_texts, *[a.content for a in all_atoms]]))
        vectors = dict(zip(texts, embed(texts)))
        index = IndexedVectors(active, vectors, vectors)
        ranked_atoms = RetrievalEngine(db, index, index).retrieve(user.user_id, q)
        ret_ms = (time.perf_counter() - ret_t0) * 1000.0

        vector_turns = sorted(turns, key=lambda t: float(vectors[q] @ vectors[t["content"]]), reverse=True)
        ctxs = build_arm_contexts(ranked_atoms, vector_turns, msg_by_id, byte_ceiling=byte_ceiling)

        arm_order = list(ARMS)
        random.Random(f"{seed}:{case['id']}").shuffle(arm_order)
        gen_results = {}
        for arm in arm_order:
            gen_results[arm] = generate_ollama_timed(
                q, ctxs[arm]["context"], model=model, seed=seed,
                num_predict=num_predict, think=think, request_timeout=request_timeout)

        matched_gen = None
        if ctxs["matched_c"] is not None:
            matched_gen = generate_ollama_timed(
                q, ctxs["matched_c"]["context"], model=model, seed=seed,
                num_predict=num_predict, think=think, request_timeout=request_timeout)

        prediction = {
            "id": case["id"],
            "seed": seed,
            "arm_order": arm_order,
            "answers": {arm: gen_results[arm]["answer"] for arm in ARMS},
            "api_errors": {arm: gen_results[arm]["api_error"] for arm in ARMS if gen_results[arm]["api_error"]},
            "metrics": {
                "ingestion_ms": round(ingest_ms, 2),
                "retrieval_ms": round(ret_ms, 2),
                "arms": {
                    arm: {
                        "bytes": ctxs[arm]["bytes"],
                        "included_count": len(ctxs[arm]["included_ids"]),
                        "omitted_count": len(ctxs[arm]["omitted_ids"]),
                        "generation_ms": gen_results[arm]["generation_ms"],
                        "first_token_ms": gen_results[arm]["first_token_ms"],
                        "prompt_tokens": gen_results[arm]["prompt_tokens"],
                        "eval_tokens": gen_results[arm]["eval_tokens"],
                    }
                    for arm in ARMS
                },
                "absent_quotes_count": len(ctxs["absent_quotes"]),
                "displaced_by_quotes_count": len(ctxs["displaced_by_quotes"]),
            },
        }
        if matched_gen is not None:
            prediction["matched_c_sensitivity"] = {
                "answer": matched_gen["answer"],
                "bytes": ctxs["matched_c"]["bytes"],
                "included_ids": ctxs["matched_c"]["included_ids"],
            }

        trace = {
            "id": case["id"],
            "seed": seed,
            "query": q,
            "cross_session_withdrawal": cross_session_withdrawal,
            "ingestion": ingestion_traces,
            "atoms": [
                {
                    "memory_id": str(a.memory_id),
                    "subject": a.subject,
                    "attribute": a.attribute,
                    "value": a.value,
                    "active": a.is_active,
                    "quote": a.source_quote,
                    "source_message_id": str(a.source_message_id) if a.source_message_id else None,
                }
                for a in all_atoms
            ],
            "ranked_candidate_ids": [str(r["atom"].memory_id) for r in ranked_atoms],
            "contexts": {arm: ctxs[arm] for arm in ARMS},
            "displaced_by_quotes": ctxs["displaced_by_quotes"],
            "absent_quotes": ctxs["absent_quotes"],
            "answers": prediction["answers"],
        }
        return prediction, trace


def main() -> None:
    parser = argparse.ArgumentParser(description="Run Phase 3B fair four-condition evaluation.")
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--predictions-out", type=Path, required=True)
    parser.add_argument("--traces-out", type=Path, required=True)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--model", default="llama3.2:3b")
    parser.add_argument("--byte-ceiling", type=int, default=BYTE_CEILING)
    parser.add_argument("--cross-session-withdrawal", action="store_true")
    parser.add_argument("--resume", action="store_true")
    args = parser.parse_args()

    if (ROOT / "frontend/public").resolve() in args.traces_out.resolve().parents:
        raise SystemExit("Refusing to write private traces into frontend/public")

    _require_isolated_db()
    cases = json.loads(args.input.read_text())
    if args.predictions_out.resolve() == args.traces_out.resolve():
        raise SystemExit("Predictions and traces require separate files")
    signature = hashlib.sha256(args.input.read_bytes())
    signature.update(Path(__file__).read_bytes())
    signature.update(json.dumps([args.model, args.seed, args.byte_ceiling,
                                 args.cross_session_withdrawal, os.getenv("OLLAMA_CHAT_MODEL")]).encode())
    run_id = signature.hexdigest()
    done_ids = set()
    if args.predictions_out.exists() or args.traces_out.exists():
        if not args.resume or not (args.predictions_out.exists() and args.traces_out.exists()):
            raise SystemExit("Resume requires both existing outputs and --resume")
        def rows(path):
            return (json.loads(line) for line in path.read_text().splitlines() if line.strip())

        for pred, trace in zip(rows(args.predictions_out), rows(args.traces_out), strict=True):
            if (pred.get("run_id") != run_id or trace.get("run_id") != run_id
                    or pred["id"] != trace["id"] or pred["id"] in done_ids
                    or pred["answers"] != trace["answers"] or pred.get("api_errors")):
                raise SystemExit("Incompatible or failed run. Use fresh output paths.")
            done_ids.add(pred["id"])

    args.predictions_out.parent.mkdir(parents=True, exist_ok=True)
    args.traces_out.parent.mkdir(parents=True, exist_ok=True)
    with args.predictions_out.open("a") as pf, args.traces_out.open("a") as tf:
        for case in cases:
            if case["id"] in done_ids:
                continue
            pred, trace = run_case(
                case,
                seed=args.seed,
                cross_session_withdrawal=args.cross_session_withdrawal,
                model=args.model,
                byte_ceiling=args.byte_ceiling,
            )
            pred["run_id"] = trace["run_id"] = run_id
            print(json.dumps(pred), file=pf, flush=True)
            print(json.dumps(trace), file=tf, flush=True)


if __name__ == "__main__":
    main()
