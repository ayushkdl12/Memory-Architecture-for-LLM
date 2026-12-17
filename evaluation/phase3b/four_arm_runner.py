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
import subprocess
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


def classify_route(*, withdrawal: bool, explicit: bool, stats: dict) -> str:
    """Describe how an ingestion turn was processed, from real counters.

    LLM usage is never inferred from the number of accepted atoms: a model
    call can legitimately return zero atoms, and a deterministic rule can fire
    without any model call.
    """
    if withdrawal:
        return "withdrawal"
    if stats.get("llm_errors"):
        return "llm_failure"
    calls = stats.get("llm_calls", 0)
    accepted = stats.get("llm_accepted", 0)
    if calls == 0:
        return "rules_only" if explicit else "no_extraction_needed"
    if explicit and accepted:
        return "hybrid"
    if accepted:
        return "llm_only"
    return "llm_zero_atoms"


def extraction_llm():
    """LLM for extraction: OLLAMA_EXTRACTOR_MODEL when set, else the chat LLM.

    Keeping extraction on a fixed model while the reader model varies is what
    makes Experiment A a matched comparison.
    """
    from app.config import settings
    from app.provider import get_llm

    base = get_llm()
    if settings.llm_provider.lower() != "ollama":
        return base
    model = settings.effective_extractor_model
    if getattr(base, "chat_model", None) == model:
        return base
    from app.services.ollama import OllamaLLM

    return OllamaLLM(
        base_url=settings.ollama_base_url,
        chat_model=model,
        embed_model=settings.ollama_embed_model,
        vision_model=settings.ollama_vision_model,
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


# ---------------------------------------------------------------------------
# Reproducibility manifest
# ---------------------------------------------------------------------------
# A run is identified by everything that can change its numbers: the data,
# the code, the models and the decoding settings. --resume refuses to continue
# when the current identity differs from the stored manifest, so results from
# incompatible configurations can never be merged into one output file.

MANIFEST_FIELDS_EXCLUDED_FROM_FINGERPRINT = ("created_at", "fingerprint")


def sha256_file(path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def git_revision(root=None) -> str | None:
    try:
        out = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=root, capture_output=True,
            text=True, timeout=10,
        )
        return out.stdout.strip() or None
    except Exception:  # noqa: BLE001 - manifest fields must never break a run
        return None


def manifest_fingerprint(manifest: dict) -> str:
    payload = {k: v for k, v in manifest.items()
               if k not in MANIFEST_FIELDS_EXCLUDED_FROM_FINGERPRINT}
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, default=str).encode()
    ).hexdigest()


def build_manifest(*, dataset_path, model: str, seed: int, byte_ceiling: int,
                   cross_session_withdrawal: bool,
                   reader_prompt: str, extraction_prompt: str | None,
                   model_tags: dict | None, code_paths, extra: dict | None = None) -> dict:
    """Describe a run's identity. Pure except for hashing files on disk."""
    manifest = {
        "version": 1,
        "git_revision": git_revision(Path(dataset_path).resolve().parents[2]),
        "dataset": str(dataset_path),
        "dataset_sha256": sha256_file(dataset_path),
        "model": model,
        "model_digests": {k: v for k, v in sorted((model_tags or {}).items())},
        "seed": seed,
        "temperature": 0,
        "byte_ceiling": byte_ceiling,
        "cross_session_withdrawal": cross_session_withdrawal,
        "reader_prompt_sha256": hashlib.sha256(reader_prompt.encode()).hexdigest(),
        "extraction_prompt_sha256": (
            hashlib.sha256(extraction_prompt.encode()).hexdigest()
            if extraction_prompt is not None else None
        ),
        "code_sha256": {str(p): sha256_file(p) for p in code_paths if Path(p).exists()},
        "num_ctx": None,  # generation uses the model's default context
        "num_predict": 30,
        "top_k": 8,
        **(extra or {}),
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    manifest["fingerprint"] = manifest_fingerprint(manifest)
    return manifest


def write_manifest(path: Path, manifest: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(manifest, indent=2, default=str), encoding="utf-8")
    os.replace(tmp, path)  # atomic on the same filesystem


def check_resume_manifest(path: Path, current: dict) -> None:
    """Refuse to resume when the stored run identity differs from the current one."""
    if not path.exists():
        return
    stored = json.loads(path.read_text(encoding="utf-8"))
    if stored.get("fingerprint") != current["fingerprint"]:
        changed = sorted(
            k for k in set(stored) | set(current)
            if k not in MANIFEST_FIELDS_EXCLUDED_FROM_FINGERPRINT
            and stored.get(k) != current.get(k)
        )
        raise SystemExit(
            f"Refusing to resume: configuration differs from {path} "
            f"in {changed}. Use a fresh output path."
        )


def drop_partial_tail(path: Path) -> int:
    """Remove a torn final line left by an interrupted write; return rows kept."""
    if not path.exists():
        return 0
    lines = path.read_text(encoding="utf-8").splitlines()
    kept = []
    for line in lines:
        if not line.strip():
            continue
        try:
            json.loads(line)
        except json.JSONDecodeError:
            break
        kept.append(line)
    if len(kept) != len([line for line in lines if line.strip()]):
        with path.open("w", encoding="utf-8") as out:
            out.write("\n".join(kept) + ("\n" if kept else ""))
    return len(kept)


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
                          base_url: str = "http://localhost:11434") -> dict:
    """Call Ollama /api/generate with streaming to capture first-token and total latency."""
    prompt = READER_HEADER + context + "\nQuestion: " + question
    t0 = time.perf_counter()
    ttft_ms = None
    chunks: list[str] = []
    prompt_tokens = None
    eval_tokens = None
    try:
        resp = requests.post(
            f"{base_url.rstrip('/')}/api/generate",
            json={
                "model": model,
                "prompt": prompt,
                "stream": True,
                "options": {"temperature": 0, "seed": seed, "num_predict": num_predict},
            },
            stream=True,
            timeout=120,
        )
        resp.raise_for_status()
        for raw_line in resp.iter_lines():
            if not raw_line:
                continue
            part = json.loads(raw_line)
            if part.get("response"):
                if ttft_ms is None:
                    ttft_ms = (time.perf_counter() - t0) * 1000.0
                chunks.append(part["response"])
            if part.get("done"):
                prompt_tokens = part.get("prompt_eval_count")
                eval_tokens = part.get("eval_count")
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
             history_policy: str = "session") -> tuple[dict, dict]:
    """Run one conversation through isolated structured ingestion and all 4 arms.

    ``history_policy`` controls what the extractor sees of earlier turns:
    "session" mirrors production chat (up to the last 6 turns of the same
    session, never later turns); "none" reproduces the legacy empty context
    for explicitly labeled controlled experiments.
    """
    if history_policy not in ("session", "none"):
        raise ValueError(f"unknown history_policy {history_policy!r}")
    sys.path[:0] = [str(ROOT / "evaluation" / "locomo"), str(ROOT / "backend")]
    from run import embed
    from replay import IndexedVectors
    from app.database import SessionLocal
    from app.demo import get_or_create_demo_user
    from app.models import ChatSession, MemoryAtom, Message
    from app.provider import get_llm
    from app.services.extractor import MemoryExtractor, _explicit_slot, is_withdrawal
    from app.services.retrieval import RetrievalEngine
    from app.services.temporal import TemporalManager
    from sqlalchemy import select

    turns = normalize_turns(case)
    with SessionLocal() as db:
        user = get_or_create_demo_user(db)
        if db.scalar(select(MemoryAtom).where(MemoryAtom.user_id == user.user_id).limit(1)):
            raise RuntimeError("Database is not empty; use a fresh isolated memory_phase3b_* DB")

        extractor = MemoryExtractor(extraction_llm())
        manager = TemporalManager(db)
        session_map: dict[str, ChatSession] = {}
        last_msg_by_session: dict[str, Any] = {}
        previous_global_id = None
        msg_by_id: dict[Any, dict] = {}
        history_by_session: dict[str, list[str]] = {}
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

            # Production chat passes the recent turns of the same session to
            # the extractor; chronological history only, never later turns.
            history = history_by_session.get(sid_key, [])
            turn_context = ("\n".join(history[-6:])
                            if history_policy == "session" else "")
            t_ext0 = time.perf_counter()
            stats: dict = {}
            atoms = extractor.extract(t["content"], turn_context, stats=stats)
            ext_ms = (time.perf_counter() - t_ext0) * 1000.0
            history_by_session.setdefault(sid_key, []).append(
                "user: " + t["content"])
            route = classify_route(
                withdrawal=is_withdrawal(t["content"]),
                explicit=bool(_explicit_slot(t["content"])),
                stats=stats,
            )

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
                "extraction": stats,
                "history_policy": history_policy,
                "context_turns": len(turn_context.splitlines()) if turn_context else 0,
                "accepted_atoms": len(atoms),
                "withdrawn_memory_id": str(withdrawn_id) if withdrawn_id else None,
                "lifecycle": [{"memory_id": str(c.memory_id), "action": c.action,
                               "closed_memory_id": str(c.closed_memory_id) if c.closed_memory_id else None}
                              for c in created],
                "extraction_ms": round(ext_ms, 2),
            })

        ingest_ms = (time.perf_counter() - ingest_t0) * 1000.0
        all_atoms = db.scalars(select(MemoryAtom)).all()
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
            gen_results[arm] = generate_ollama_timed(q, ctxs[arm]["context"], model=model, seed=seed)

        matched_gen = None
        if ctxs["matched_c"] is not None:
            matched_gen = generate_ollama_timed(q, ctxs["matched_c"]["context"], model=model, seed=seed)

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
    parser.add_argument("--model",
                        default=os.getenv("OLLAMA_READER_MODEL") or "llama3.2:3b")
    parser.add_argument("--byte-ceiling", type=int, default=BYTE_CEILING)
    parser.add_argument("--cross-session-withdrawal", action="store_true")
    parser.add_argument("--history-policy", choices=("session", "none"),
                        default="session",
                        help="Extraction history: 'session' mirrors production chat "
                             "(default); 'none' is the legacy empty-context experiment.")
    parser.add_argument("--resume", action="store_true")
    args = parser.parse_args()

    if "frontend/public" in str(args.traces_out):
        raise SystemExit("Refusing to write private traces into frontend/public")

    _require_isolated_db()
    cases = json.loads(args.input.read_text())
    done_ids = set()
    if args.predictions_out.exists():
        if not args.resume:
            raise SystemExit(f"Output {args.predictions_out} exists; pass --resume or use a fresh path.")
        # Recover from an interrupted write before trusting the row count.
        drop_partial_tail(args.predictions_out)
        if args.traces_out.exists():
            drop_partial_tail(args.traces_out)
        done_ids = {json.loads(l)["id"] for l in args.predictions_out.read_text().splitlines() if l.strip()}

    # Reproducibility manifest: identity of data + code + models + decoding.
    model_tags = None
    try:
        response = requests.get("http://127.0.0.1:11434/api/tags", timeout=10)
        response.raise_for_status()
        model_tags = {m["name"]: m["digest"] for m in response.json()["models"]}
    except Exception:  # noqa: BLE001 - offline unit use must still work
        model_tags = None
    extraction_prompt = None
    try:
        sys.path.insert(0, str(ROOT / "backend"))
        from app.services.extractor import EXTRACTION_PROMPT as extraction_prompt  # noqa: PLC0415
    except Exception:  # noqa: BLE001
        extraction_prompt = None
    manifest = build_manifest(
        dataset_path=args.input,
        model=args.model,
        seed=args.seed,
        byte_ceiling=args.byte_ceiling,
        cross_session_withdrawal=args.cross_session_withdrawal,
        reader_prompt=READER_HEADER,
        extraction_prompt=extraction_prompt,
        model_tags=model_tags,
        code_paths=[
            Path(__file__).resolve(),
            ROOT / "backend/app/services/extractor.py",
            ROOT / "backend/app/services/temporal.py",
            ROOT / "backend/app/services/retrieval.py",
            ROOT / "backend/app/services/context.py",
            ROOT / "backend/app/services/retention.py",
            ROOT / "backend/app/vectorstore.py",
            ROOT / "backend/app/models.py",
        ],
        extra={
            "embedding_model": os.getenv("OLLAMA_EMBED_MODEL"),
            "llm_provider": os.getenv("LLM_PROVIDER"),
            "history_policy": args.history_policy,
            "reader_model": args.model,
            "extractor_model": (os.getenv("OLLAMA_EXTRACTOR_MODEL")
                                or os.getenv("OLLAMA_CHAT_MODEL")
                                or "llama3.2:3b"),
        },
    )
    manifest_path = args.predictions_out.parent / "manifest.json"
    if args.resume:
        check_resume_manifest(manifest_path, manifest)
    write_manifest(manifest_path, manifest)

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
                history_policy=args.history_policy,
            )
            print(json.dumps(pred), file=pf, flush=True)
            print(json.dumps(trace), file=tf, flush=True)
            # Make each completed case durable before starting the next one.
            for handle in (pf, tf):
                os.fsync(handle.fileno())


if __name__ == "__main__":
    main()
