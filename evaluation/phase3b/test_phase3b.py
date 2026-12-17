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


def test_route_classification_uses_real_counters():
    route = far.classify_route
    assert route(withdrawal=True, explicit=False, stats={}) == "withdrawal"
    assert route(withdrawal=False, explicit=True, stats={"llm_calls": 0}) == "rules_only"
    assert route(withdrawal=False, explicit=False, stats={"llm_calls": 0}) == "no_extraction_needed"
    # a model call that returned nothing is NOT "rules only"
    assert route(withdrawal=False, explicit=False,
                 stats={"llm_calls": 1, "llm_accepted": 0}) == "llm_zero_atoms"
    assert route(withdrawal=False, explicit=True,
                 stats={"llm_calls": 1, "llm_accepted": 2}) == "hybrid"
    assert route(withdrawal=False, explicit=False,
                 stats={"llm_calls": 1, "llm_accepted": 2}) == "llm_only"
    assert route(withdrawal=False, explicit=False, stats={"llm_errors": 1}) == "llm_failure"


def test_quote_provenance_must_match_the_atoms_own_source():
    import audit_fourarm_150 as audit

    atoms = [
        {"value": "Alder 101", "quote": "I live in Alder 101"},
        {"value": "Birch 202", "quote": "I work at Birch 202"},
    ]
    turns = ["I live in Alder 101", "I work at Birch 202"]

    def reasons(lines, active=atoms, source=turns):
        return [m["reason"] for m in audit.verify_quote_lines(lines, active, source)]

    assert reasons(["User lives in Alder 101. [source: I live in Alder 101]"]) == []
    # a quote that belongs to ANOTHER active atom must fail
    assert reasons(["User lives in Alder 101. [source: I work at Birch 202]"]) == [
        "quote_not_from_this_atom"]
    # claiming no quote while one exists must fail
    assert reasons(["User lives in Alder 101. [source: source quote unavailable]"]) == [
        "missing_quote_although_available"]
    # a quote with no basis in the conversation must fail
    unsupported = [{"value": "Alder 101", "quote": "I live in Alder 999"}]
    assert reasons(["User lives in Alder 101. [source: I live in Alder 999]"],
                   active=unsupported) == ["quote_not_in_source_turns"]
    # unknown atom text and truly missing quotes are handled explicitly
    assert reasons(["Nobody said this. [source: x]"]) == [
        "atom_part_not_in_active_values"]
    assert reasons(["User likes tea. [source: source quote unavailable]"],
                   active=[{"value": "tea", "quote": None}], source=[]) == []


def test_manifest_identity_blocks_incompatible_resume(tmp_path: Path):
    data = tmp_path / "cases.json"
    data.write_text('[{"id": 1}]')
    code = tmp_path / "code.py"
    code.write_text("x = 1")
    kw = dict(dataset_path=data, model="llama3.2:3b", seed=42, byte_ceiling=768,
              cross_session_withdrawal=False, reader_prompt="read",
              extraction_prompt="extract", model_tags={"llama3.2:3b": "abc"},
              code_paths=[code])

    first = far.build_manifest(**kw)
    again = far.build_manifest(**kw)
    assert first["fingerprint"] == again["fingerprint"], "created_at must not affect identity"
    assert far.manifest_fingerprint(first) == first["fingerprint"]

    manifest_path = tmp_path / "manifest.json"
    far.write_manifest(manifest_path, first)
    far.check_resume_manifest(manifest_path, again)  # identical config resumes

    with pytest.raises(SystemExit):
        far.check_resume_manifest(manifest_path, far.build_manifest(**{**kw, "seed": 7}))

    code.write_text("x = 2")
    with pytest.raises(SystemExit):
        far.check_resume_manifest(manifest_path, far.build_manifest(**kw))


def test_drop_partial_tail_recovers_interrupted_rows(tmp_path: Path):
    rows = tmp_path / "rows.jsonl"
    rows.write_text('{"id": 1}\n{"id": 2}\n{"id": 3, "tr')
    assert far.drop_partial_tail(rows) == 2
    assert rows.read_text() == '{"id": 1}\n{"id": 2}\n'
    assert far.drop_partial_tail(rows) == 2  # idempotent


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
