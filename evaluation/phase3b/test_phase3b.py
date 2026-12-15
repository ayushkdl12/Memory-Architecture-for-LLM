"""Unit and smoke tests for Phase 3B tooling (no Ollama or DB required)."""
from __future__ import annotations

import json
import sys
from pathlib import Path
from types import SimpleNamespace
from datetime import datetime, timezone

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import validate_dataset as vd
import score_four_arm as sfa
import four_arm_runner as far
import replay_150 as r150


def test_validate_30_cases_and_blinded_export(tmp_path: Path):
    holdout = json.loads((HERE.parent / "phase3" / "untouched_holdout.json").read_text())
    summary = vd.validate_cases(holdout, require_30=True)
    assert summary["valid"] is True
    assert summary["n_cases"] == 30

    pub = tmp_path / "public.json"
    priv = tmp_path / "private.json"
    exp = vd.export_split(holdout, pub, priv)
    assert exp["n_cases"] == 30
    pub_rows = json.loads(pub.read_text())
    assert all("expected" not in row and "stale" not in row for row in pub_rows)


def test_pack_utf8_units_enforces_768_byte_ceiling():
    units = [(f"u{i}", "A" * 200) for i in range(6)]
    packed = far.pack_utf8_units(units, byte_ceiling=768, wrap_memory_tags=True)
    assert packed["bytes"] <= 768
    assert len(packed["included_ids"]) == 3
    assert len(packed["omitted_ids"]) == 3
    assert packed["context"].startswith("<memory context>\n")
    assert packed["context"].endswith("\n</memory context>")


def test_build_arm_contexts_detects_quote_displacement():
    now = datetime(2026, 12, 11, tzinfo=timezone.utc)
    atoms = [
        {
            "atom": SimpleNamespace(
                memory_id=f"m{i}",
                memory_type="FACT",
                priority="MEDIUM",
                is_confirmed=True,
                valid_from=now,
                content=f"User fact number {i} is Value{i}",
                source_quote="Q" * 180,
                source_message_id=f"msg{i}",
            ),
            "score": 0.9 - i * 0.05,
        }
        for i in range(6)
    ]
    msg_by_id = {f"msg{i}": {"turn_id": f"t{i}"} for i in range(6)}
    ctxs = far.build_arm_contexts(atoms, [], msg_by_id, byte_ceiling=768)
    assert ctxs["memory"]["bytes"] <= 768
    assert ctxs["memory_quotes"]["bytes"] <= 768
    assert len(ctxs["displaced_by_quotes"]) > 0
    assert ctxs["matched_c"] is not None
    assert ctxs["matched_c"]["included_ids"] == ctxs["memory_quotes"]["included_ids"]


def test_score_four_arm_metrics_and_mcnemar():
    refs = [
        {"id": 0, "category": "replacement", "expected": "Dune 590", "stale": "Fern 521"},
        {"id": 1, "category": "two_people", "expected": "Alder 101", "wrong_person": "Birch 202"},
        {"id": 2, "category": "negation", "expected": "Unknown", "stale": "Pine 303"},
    ]
    preds = [
        {
            "id": 0,
            "answers": {
                "stateless": "Unknown",
                "vector": "Fern 521",
                "memory": "Dune 590",
                "memory_quotes": "Dune 590",
            },
        },
        {
            "id": 1,
            "answers": {
                "stateless": "Unknown",
                "vector": "Birch 202",
                "memory": "Alder 101",
                "memory_quotes": "Alder 101",
            },
        },
        {
            "id": 2,
            "answers": {
                "stateless": "Unknown",
                "vector": "Pine 303",
                "memory": "Unknown",
                "memory_quotes": "Unknown",
            },
        },
    ]
    report = sfa.aggregate_scores(preds, refs)
    assert report["arms"]["memory"]["current_value_correct"] == "2/2"
    assert report["arms"]["memory"]["appropriate_abstention"] == "1/1"
    assert report["arms"]["vector"]["stale_assertions"] == "2/2"
    assert report["arms"]["vector"]["wrong_person_assertions"] == "1/1"
    assert report["paired"]["memory_vs_vector"]["wins"] == 3
    assert report["paired"]["memory_vs_vector"]["losses"] == 0
    assert report["paired"]["memory_vs_vector"]["exact_mcnemar_p"] == 0.25


def test_replay_150_compare_runs():
    cases = [
        {"id": 0, "group": "update", "query": "Who is my employer?", "expected": "Dune 590"},
        {"id": 1, "group": "recall", "query": "Who is my employer?", "expected": "Cedar 417"},
    ]
    arch = {
        0: {"id": 0, "answers": {"stateless": "Unknown", "vector": "Dune", "memory": "Old"},
            "correct": {"stateless": False, "vector": True, "memory": False}},
        1: {"id": 1, "answers": {"stateless": "Unknown", "vector": "Cedar", "memory": "Cedar"},
            "correct": {"stateless": False, "vector": True, "memory": True}},
    }
    curr = {
        0: {"id": 0, "answers": {"stateless": "Unknown", "vector": "Dune", "memory": "Dune 590"},
            "correct": {"stateless": False, "vector": True, "memory": True, "memory_quotes": True}},
        1: {"id": 1, "answers": {"stateless": "Unknown", "vector": "Cedar", "memory": "Cedar 417"},
            "correct": {"stateless": False, "vector": True, "memory": True, "memory_quotes": True}},
    }
    summary = r150.compare_runs(cases, arch, curr)
    assert summary["overall"]["memory"]["archived_correct"] == 1
    assert summary["overall"]["memory"]["current_correct"] == 2
    assert summary["overall"]["memory"]["wins"] == [0]
    assert summary["overall"]["memory"]["losses"] == []


@pytest.mark.parametrize("end", [[], [{"error": "failed"}], [{"done": True}]])
def test_reader_requires_successful_terminal_chunk(monkeypatch, end):
    parts = [{"response": "partial"}, *end]
    response = SimpleNamespace(raise_for_status=lambda: None,
                               iter_lines=lambda: map(json.dumps, parts))
    monkeypatch.setattr(far.requests, "post", lambda *a, **kw: response)
    result = far.generate_ollama_timed("Question", "")
    assert bool(result["api_error"]) == (end != [{"done": True}])


def test_manual_validation_checks_turn_order_and_actual_bytes(tmp_path):
    sys.path.insert(0, str(HERE.parent / "manual"))
    import validate_results as validator

    qid, turns = next(iter(validator.expected_turns().items()))
    path = tmp_path / f"{qid}.json"
    answers = dict.fromkeys(far.ARMS, "Unknown")
    pred = dict(id=qid, answers=answers, metrics={"arms": {a: {"bytes": 0} for a in far.ARMS}})
    trace = dict(id=qid, answers=answers, ingestion=[dict(turn_id=t) for t in turns],
                 contexts={a: dict(context="", bytes=0) for a in far.ARMS})

    def check():
        path.write_text(json.dumps(dict(prediction=pred, trace=trace)))
        errors = []
        validator.validate_question(path, errors)
        return errors

    assert not check()
    trace["ingestion"].pop()
    trace["contexts"]["memory"]["context"] = "é" * 385
    assert len(check()) == 2
