"""Live extraction + answer benchmark of the NEWER Ollama models on the
EXACT frozen cases (synthetic 150 + untouched holdout 30).

Why this exists: the DB-bound harnesses (synthetic/experiment.py,
phase3/run.py, phase3b/four_arm_runner.py) all hard-code the reader
``llama3.2:3b`` and require a disposable PostgreSQL database. On this
machine llama3.2:3b is not pulled and PostgreSQL is not running, so the
newest installed models (deepseek-r1:8b/14b, gemma4:12b, qwen3.8:27b)
cannot be evaluated at all through those paths.

This runner reuses the *production* components unchanged --
MemoryExtractor (deterministic _explicit_slot routing + complete_json),
the versioning/withdrawal rules of TemporalManager reimplemented over an
in-memory atom list with the same semantics, all-minilm embeddings via
Ollama, and assemble_memory_context -- but swaps the reader/extractor
model via ``--model`` and needs no database. The same case files, scorer
(normalized containment of expected AND absence of stale) and the four
arms (stateless/vector/memory/memory_quotes) as experiment.py are used,
so the numbers are directly comparable to test_results.jsonl /
untouched_pilot_results.jsonl (whose reader was llama3.2:3b).

Deliberate, documented deviations from experiment.py (forced by hardware,
not by choice):
- Vector arm ranks turns by cosine similarity only (top-8) instead of
  going through PostgreSQL + RetrievalEngine; with <=3 turns per case the
  ranking input is identical.
- Memory arm ranks active atoms by (priority weight, recency, similarity)
  mirroring RetrievalEngine, instead of querying the DB.
- Conclusions therefore cover extraction quality, JSON validity,
  thinking-token cost and end-to-end answer accuracy on templated cases;
  they do NOT replace the DB-backed Phase 3/3B evidence.
"""
from __future__ import annotations

import argparse
import json
import random
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

from app.services.context import assemble_memory_context  # noqa: E402
from app.services.extractor import MemoryExtractor, is_withdrawal  # noqa: E402
from app.services.ollama import OllamaLLM  # noqa: E402

VERSIONED = {"FACT", "PREFERENCE", "GOAL", "RULE"}
PRIO_W = {"CRITICAL": 4, "HIGH": 3, "MEDIUM": 2, "LOW": 1}


def normalized(text: str) -> str:
    return " ".join(re.findall(r"\w+", str(text).casefold()))


class SimAtom:
    """Minimal stand-in exposing the attributes assemble_memory_context reads."""
    __slots__ = ("memory_type", "priority", "is_confirmed", "content",
                 "value", "subject", "attribute", "source_quote",
                 "is_active", "valid_from", "seq")

    def __init__(self, atom: dict, seq: int):
        self.memory_type = atom["memory_type"]
        self.priority = atom["priority"]
        self.is_confirmed = atom["confidence_score"] >= 0.6
        self.content = atom["content"]
        self.value = atom["value"]
        self.subject = atom["subject"]
        self.attribute = atom["attribute"]
        self.source_quote = atom.get("source_quote") or ""
        self.is_active = True
        self.valid_from = datetime.now(timezone.utc)
        self.seq = seq


def withdraw_previous(atoms: list[SimAtom], message: str,
                      prev_buyers: list[SimAtom] | None) -> bool:
    """Mirror TemporalManager.withdraw_previous: close the single active
    user FACT/PREFERENCE/GOAL atom sourced from the previous message when
    the current message is an explicit withdrawal."""
    if prev_buyers is None or not is_withdrawal(message):
        return False
    active = [a for a in prev_buyers if a.is_active]
    if len(active) != 1:
        return False
    a = active[0]
    if a.subject != "user" or a.memory_type not in {"FACT", "PREFERENCE", "GOAL"}:
        return False
    a.is_active = False
    return True


def process_atoms(atoms: list[SimAtom], new_atoms: list[dict]) -> int:
    """Mirror TemporalManager._upsert_atom semantics in memory."""
    created = 0
    for na in new_atoms:
        existing = next((a for a in atoms if a.is_active
                         and a.subject == na["subject"]
                         and a.attribute == na["attribute"]
                         and (na["memory_type"] == "EVENT"
                              or a.memory_type in VERSIONED)), None)
        if existing is not None and na["memory_type"] == "EVENT":
            existing = next((a for a in atoms if a.is_active
                             and a.subject == na["subject"]
                             and a.attribute == na["attribute"]
                             and a.memory_type == "EVENT"
                             and a.value == na["value"]
                             and a.content == na["content"]), None)
        if existing is None:
            atoms.append(SimAtom(na, len(atoms)))
            created += 1
        elif existing.memory_type == na["memory_type"] \
                and existing.value.strip() == na["value"].strip() \
                and (na["memory_type"] in VERSIONED
                     or existing.content == na["content"]):
            pass  # REINFORCE: no new row
        elif na["memory_type"] in VERSIONED or existing.memory_type in VERSIONED:
            existing.is_active = False
            atoms.append(SimAtom(na, len(atoms)))
            created += 1
        else:
            atoms.append(SimAtom(na, len(atoms)))
            created += 1
    return created


def answer(llm: OllamaLLM, question: str, context: str) -> str:
    prompt = ("Answer the question briefly using only the supplied context. "
              "If the answer is absent, reply Unknown.\n" + context
              + "\nQuestion: " + question)
    resp = llm.http.post("/api/generate", json={
        "model": llm.chat_model, "prompt": prompt, "stream": False,
        "think": False,
        "options": {"temperature": 0, "seed": 42, "num_predict": 512},
    })
    resp.raise_for_status()
    return (resp.json().get("response") or "").strip()


def evaluate_case(case: dict, extractor: MemoryExtractor,
                  llm: OllamaLLM) -> dict:
    atoms: list[SimAtom] = []
    elapsed: list[float] = []
    prev_atoms: list[SimAtom] | None = None
    seq_counter = 0
    for message in case["turns"]:
        t0 = time.perf_counter()
        new_atoms = extractor.extract(message, "")
        elapsed.append(time.perf_counter() - t0)
        before = list(atoms)
        withdraw_previous(atoms, message, prev_atoms)
        created = process_atoms(atoms, new_atoms)
        prev_atoms = atoms[len(before):] if created else []
        _ = seq_counter
    all_atoms = atoms
    active = [a for a in all_atoms if a.is_active]
    q = case["query"]
    texts = list(dict.fromkeys([q, *case["turns"], *[a.content for a in all_atoms]]))
    import numpy as np
    vecs = {t: np.asarray(v, dtype=np.float64)
            for t, v in zip(texts, llm.embed(texts))}
    qv = vecs[q]

    def cos(t: str) -> float:
        a, b = qv, vecs[t]
        d = float(np.linalg.norm(a) * np.linalg.norm(b))
        return float(a @ b / d) if d else 0.0

    ranked = sorted(active, key=lambda a: (-PRIO_W.get(a.priority, 2),
                                           -cos(a.content), -a.seq))
    block, included = assemble_memory_context(
        [{"atom": a, "direct_lookup": False} for a in ranked])
    quote_lines = [f"{i['atom'].content} [source: {i['atom'].source_quote or '[source quote unavailable]'}]"
                   for i in included]
    quote_block = ("\n".join(["<memory context>", *quote_lines,
                             "</memory context>"]) if quote_lines else "")
    raw = sorted(case["turns"], key=cos, reverse=True)[:8]
    contexts = {"stateless": "", "vector": "\n".join(raw),
                "memory": block, "memory_quotes": quote_block}
    answers = {name: answer(llm, q, ctx) for name, ctx in contexts.items()}
    expected = normalized(case["expected"])

    def correct(text: str) -> bool:
        return expected in normalized(text) and not (
            case.get("stale") and normalized(case["stale"]) in normalized(text))

    return dict(id=case["id"], group=case["group"], case=case,
                answers=answers, contexts=contexts,
                evidence=dict(atoms=[dict(subject=a.subject,
                                           attribute=a.attribute, value=a.value,
                                           active=a.is_active,
                                           quote=a.source_quote)
                                      for a in all_atoms]),
                correct={n: bool(correct(t)) for n, t in answers.items()},
                stored=any(expected in normalized(a.content) for a in active),
                injected=expected in normalized(block),
                extraction_seconds=elapsed,
                active_atoms=len(active), total_atoms=len(all_atoms))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", required=True)
    ap.add_argument("--cases", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--limit", type=int, default=0)
    args = ap.parse_args()

    llm = OllamaLLM(chat_model=args.model)
    extractor = MemoryExtractor(llm)
    cases = json.loads(args.cases.read_text(encoding="utf-8"))
    if args.limit:
        cases = cases[: args.limit]
    done = set()
    if args.out.exists():
        done = {json.loads(l)["id"] for l in
                args.out.read_text(encoding="utf-8").splitlines() if l.strip()}
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("a", encoding="utf-8") as f:
        for case in cases:
            if case["id"] in done:
                continue
            res = evaluate_case(case, extractor, llm)
            print(json.dumps(res), file=f, flush=True)
            print(f"{args.model} case={case['id']} group={case['group']} "
                  f"correct={res['correct']} "
                  f"ext_s={[round(x,1) for x in res['extraction_seconds']]}",
                  flush=True)


if __name__ == "__main__":
    main()
