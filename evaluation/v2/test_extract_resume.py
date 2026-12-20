import json
from datetime import datetime
from types import SimpleNamespace
from collections import Counter

import pytest

from evaluation.v2.extraction_checkpoint import cached_extract


def setup_model(tmp_path):
    return SimpleNamespace(
        cache=tmp_path / "base.cache",
        llm=SimpleNamespace(chat_model="test-model"),
        stats=Counter(),
    )


def test_roundtrip_and_hit(tmp_path):
    model = setup_model(tmp_path)
    turns = [(1, datetime(2024, 1, 1), "hello", "ctx")]
    expected_atoms = [[{"value": "x"}]]
    calls = []

    def extract(ts, model, v1):
        calls.append(1)
        return [(i, when, text, expected_atoms[0]) for i, when, text, _ in ts]

    assert cached_extract(turns, model, False, extract)[0][3] == expected_atoms[0]
    result = cached_extract(turns, model, False, extract)
    assert result == [(1, turns[0][1], "hello", expected_atoms[0])]
    assert len(calls) == 1
    assert model.stats["sidecar_hits"] == 1


def test_invalidation_by_turn_content(tmp_path):
    model = setup_model(tmp_path)
    calls = []

    def extract(ts, model, v1):
        calls.append(1)
        return [(i, when, text, []) for i, when, text, _ in ts]

    for text in ("one", "two"):
        cached_extract([(1, datetime(2024, 1, 1), text, "ctx")], model, False, extract)
    assert len(calls) == 2


def test_corruption_recomputes(tmp_path):
    model = setup_model(tmp_path)
    turns = [(1, datetime(2024, 1, 1), "hello", "ctx")]
    calls = []

    def extract(ts, model, v1):
        calls.append(1)
        return [(i, when, text, [{"n": len(calls)}]) for i, when, text, _ in ts]

    cached_extract(turns, model, False, extract)
    next(model.cache.parent.glob("*.extraction.json")).write_text(
        json.dumps({"key": "wrong", "checksum": "bad", "atoms": [[]]}),
        encoding="utf-8",
    )
    result = cached_extract(turns, model, False, extract)
    assert len(calls) == 2
    assert result[0][3] == [{"n": 2}]


def test_expiry_roundtrip_and_arm_isolation(tmp_path):
    model = setup_model(tmp_path)
    when = datetime.fromisoformat("2026-02-01T07:00:00+05:45")
    turns = [(3, when, "private turn", "prior text")]
    calls = []

    def extract(turns, model, v1):
        calls.append(v1)
        return [(3, when, "private turn", [{"expires_at": when}, {"expires_at": None}])]

    first = cached_extract(turns, model, False, extract)
    assert cached_extract(turns, model, False, extract) == first
    assert model.stats["sidecar_hits"] == 1
    cached_extract(turns, model, True, extract)
    model.llm.chat_model = "other"
    cached_extract(turns, model, True, extract)
    assert calls == [False, True, True]
    for path in tmp_path.glob("*.extraction.json"):
        assert "private turn" not in path.read_text()


def test_no_sidecar_after_discard(tmp_path):
    model = setup_model(tmp_path)
    when = datetime(2026, 1, 1)
    turns = [(0, when, "text", "")]

    def extract(turns, model, v1):
        model.stats["discarded"] += 1
        return [(0, when, "text", [])]

    cached_extract(turns, model, True, extract)
    cached_extract(turns, model, True, extract)
    assert model.stats["discarded"] == 2
    assert not list(tmp_path.glob("*.extraction.json"))
