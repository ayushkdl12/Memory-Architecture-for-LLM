"""Phase 3B.5: Controlled single-factor ablations.

1. Retention on vs. off on identical ingested snapshots with a fixed evaluation clock.
2. Priority-first vs. seeded shuffled ordering on identical candidate pools under the 768-byte ceiling.
3. Active-version filtering check (summarizing existing version_ablation.py results or running fresh).
"""
from __future__ import annotations

import argparse
import json
import os
import random
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_OUT = ROOT / "evaluation" / "phase3b" / "runs" / "ablations.json"
DEFAULT_CASES = ROOT / "evaluation" / "phase3" / "untouched_holdout.json"


def _require_isolated_db() -> str:
    db_url = os.getenv("DATABASE_URL", "")
    db_name = db_url.split("/")[-1]
    if not db_name.startswith("memory_phase3b_"):
        raise SystemExit(
            f"Refusing to run on non-isolated database '{db_name}'. "
            "Set DATABASE_URL to a dedicated memory_phase3b_* database."
        )
    return db_name


def run_ablations(cases_path: Path = DEFAULT_CASES, *, seed: int = 42) -> dict:
    sys.path[:0] = [
        str(ROOT / "evaluation" / "phase3b"),
        str(ROOT / "evaluation" / "locomo"),
        str(ROOT / "backend"),
    ]
    from four_arm_runner import BYTE_CEILING, format_atom_base, generate_ollama_timed, normalize_turns, pack_utf8_units
    from run import embed
    from replay import IndexedVectors
    from app.database import SessionLocal
    from app.demo import get_or_create_demo_user
    from app.models import ChatSession, MemoryAtom, Message
    from app.provider import get_llm
    from app.services.extractor import MemoryExtractor
    from app.services.retention import auto_archive
    from app.services.retrieval import RetrievalEngine
    from app.services.temporal import TemporalManager
    from sqlalchemy import select
    import score_four_arm as sfa

    cases = json.loads(cases_path.read_text())

    # 1. Priority-first vs. seeded shuffled ordering (identical candidate pools & 768-byte ceiling)
    ordering_results = []
    # 2. Retention on vs. off (identical snapshots & fixed evaluation clock +45 days)
    retention_results = []

    for case in cases:
        turns = normalize_turns(case)
        with SessionLocal() as db:
            user = get_or_create_demo_user(db)
            if db.scalar(select(MemoryAtom).where(MemoryAtom.user_id == user.user_id).limit(1)):
                raise RuntimeError("Database must be empty before each case")

            extractor = MemoryExtractor(get_llm())
            manager = TemporalManager(db)
            prev_id = None
            for t in turns:
                cs = ChatSession(user_id=user.user_id, title=f"Ablation {t['session_id']}")
                db.add(cs)
                db.flush()
                msg = Message(session_id=cs.session_id, role="user", content=t["content"])
                db.add(msg)
                db.flush()
                atoms = extractor.extract(t["content"], "")
                manager.withdraw_previous(user.user_id, t["content"], prev_id)
                prev_id = msg.message_id
                manager.process_atoms(user.user_id, cs.session_id, msg.message_id, atoms)

            all_atoms = db.scalars(select(MemoryAtom)).all()
            active = [a for a in all_atoms if a.is_active]
            q = case["query"]
            texts = list(dict.fromkeys([q, *[a.content for a in all_atoms]]))
            vectors = dict(zip(texts, embed(texts)))
            index = IndexedVectors(active, vectors, vectors)

            t0 = time.perf_counter()
            ranked = RetrievalEngine(db, index, index).retrieve(user.user_id, q)
            ret_ms = (time.perf_counter() - t0) * 1000.0

            # Priority-first vs. shuffled
            prio_units = [(str(r["atom"].memory_id), format_atom_base(r)) for r in ranked]
            shuf_ranked = list(ranked)
            random.Random(f"{seed}:{case['id']}").shuffle(shuf_ranked)
            shuf_units = [(str(r["atom"].memory_id), format_atom_base(r)) for r in shuf_ranked]

            prio_pack = pack_utf8_units(prio_units, byte_ceiling=BYTE_CEILING, wrap_memory_tags=True)
            shuf_pack = pack_utf8_units(shuf_units, byte_ceiling=BYTE_CEILING, wrap_memory_tags=True)

            prio_gen = generate_ollama_timed(q, prio_pack["context"], seed=seed)
            shuf_gen = (prio_gen if shuf_pack["context"] == prio_pack["context"]
                        else generate_ollama_timed(q, shuf_pack["context"], seed=seed))

            prio_score = sfa.score_prediction(case, prio_gen["answer"], api_error=prio_gen["api_error"])
            shuf_score = sfa.score_prediction(case, shuf_gen["answer"], api_error=shuf_gen["api_error"])
            ordering_results.append({
                "id": case["id"],
                "category": case.get("category") or case.get("group"),
                "priority_correct": prio_score["correct"],
                "shuffled_correct": shuf_score["correct"],
                "context_changed": prio_pack["context"] != shuf_pack["context"],
                "displaced_count": len(set(prio_pack["included_ids"]) ^ set(shuf_pack["included_ids"])),
                "retrieval_ms": round(ret_ms, 2),
            })

            # Retention on vs. off at fixed clock (+45 days)
            fixed_now = datetime.now(timezone.utc) + timedelta(days=45)
            # Age valid_from back 45 days relative to fixed_now is equivalent to passing now=fixed_now
            archived = auto_archive(db, now=fixed_now)
            active_after = [a for a in all_atoms if a.is_active]
            index_after = IndexedVectors(active_after, vectors, vectors)
            t1 = time.perf_counter()
            ranked_after = RetrievalEngine(db, index_after, index_after).retrieve(user.user_id, q)
            ret_after_ms = (time.perf_counter() - t1) * 1000.0
            ret_pack = pack_utf8_units(
                [(str(r["atom"].memory_id), format_atom_base(r)) for r in ranked_after],
                byte_ceiling=BYTE_CEILING,
                wrap_memory_tags=True,
            )
            ret_gen = (prio_gen if ret_pack["context"] == prio_pack["context"]
                       else generate_ollama_timed(q, ret_pack["context"], seed=seed))
            ret_score = sfa.score_prediction(case, ret_gen["answer"], api_error=ret_gen["api_error"])

            retention_results.append({
                "id": case["id"],
                "category": case.get("category") or case.get("group"),
                "active_before": len(active),
                "archived_count": len(archived),
                "active_after": len(active_after),
                "retention_off_correct": prio_score["correct"],
                "retention_on_correct": ret_score["correct"],
                "displaced_count": len(set(prio_pack["included_ids"]) - set(ret_pack["included_ids"])),
                "retrieval_off_ms": round(ret_ms, 2),
                "retrieval_on_ms": round(ret_after_ms, 2),
            })

    # 3. Active-version filtering summary from existing ablation_results.jsonl
    v_path = ROOT / "evaluation" / "synthetic" / "ablation_results.jsonl"
    v_rows = [json.loads(l) for l in v_path.read_text().splitlines() if l.strip()] if v_path.exists() else []
    version_ablation = {
        "source": str(v_path),
        "n_cases": len(v_rows),
        "unfiltered_correct": sum(1 for r in v_rows if r["correct"]["unfiltered"]),
        "active_correct": sum(1 for r in v_rows if r["correct"]["active"]),
        "changed_prompts": sum(1 for r in v_rows if r.get("changed_prompt")),
    }

    return {
        "dataset": str(cases_path),
        "n_cases": len(cases),
        "seed": seed,
        "ordering_ablation": {
            "priority_first_correct": sum(1 for r in ordering_results if r["priority_correct"]),
            "shuffled_correct": sum(1 for r in ordering_results if r["shuffled_correct"]),
            "contexts_changed": sum(1 for r in ordering_results if r["context_changed"]),
            "cases": ordering_results,
        },
        "retention_ablation": {
            "fixed_clock_offset_days": 45,
            "retention_off_correct": sum(1 for r in retention_results if r["retention_off_correct"]),
            "retention_on_correct": sum(1 for r in retention_results if r["retention_on_correct"]),
            "total_archived_atoms": sum(r["archived_count"] for r in retention_results),
            "cases": retention_results,
        },
        "active_version_filtering_archive": version_ablation,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Run Phase 3B.5 ablations.")
    parser.add_argument("--cases", type=Path, default=DEFAULT_CASES)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args()
    _require_isolated_db()
    report = run_ablations(args.cases)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + "\n")
    print("Ordering:", {k: v for k, v in report["ordering_ablation"].items() if k != "cases"})
    print("Retention:", {k: v for k, v in report["retention_ablation"].items() if k != "cases"})
    print("Version filtering:", report["active_version_filtering_archive"])


if __name__ == "__main__":
    main()
