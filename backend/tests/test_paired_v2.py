from pathlib import Path
import sys
from unittest.mock import Mock
import numpy as np
from sqlalchemy import select

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from evaluation.grounding import experiment_v2 as paired
from app.database import SessionLocal


def test_same_raw_membership_under_budget():
    raw = paired.raw_orders(["first", "é"*400, "last"], np.array([0.2, 1, 0.8]))
    assert raw == {"S1": ["last", "first"], "S2": ["first", "last"]}


def test_paired_isolation_and_controls(monkeypatch):
    llm = Mock()
    llm.embed.side_effect = lambda texts: [[1., 0.] for _ in texts]
    monkeypatch.setattr(paired, "get_llm", lambda: llm)
    monkeypatch.setattr(paired, "answer", lambda *_: ("Unknown", 0, 0))
    def extract(version):
        def atoms(self, turn, context):
            value = turn.split()[version]
            return [dict(memory_type="FACT", category="project", subject="user",
                         attribute="language", value=value, content=value, priority="HIGH",
                         confidence_score=0.95, source_quote=turn)]
        return atoms
    monkeypatch.setattr(paired.MemoryExtractor, "extract", extract(0))
    monkeypatch.setattr(paired.MemoryExtractorV2, "extract", extract(1))
    with SessionLocal() as db:
        users = set(db.scalars(select(paired.User.user_id)))
        row = paired.evaluate(("case", "old prior", "current latest", "language?", "latest", "prior"))
        assert users == set(db.scalars(select(paired.User.user_id)))
    result = row["results"]
    assert len(result) == 10 and result["S0"]["context"] == ""
    assert row["active_by_arm"]["S4"][0]["value"] == "latest"
    assert row["active_by_arm"]["S5"][0]["value"] == "current"
    assert result["S7"]["context"].endswith("Source: current latest")
    assert result["S8"]["context"].endswith("Value: latest")
    assert len(result["S9"]["context"].encode()) == len(result["S7"]["context"].encode())


def test_development_sets_and_withdrawal(monkeypatch):
    from evaluation.v2.development import load, verify
    llm = Mock()
    llm.embed.side_effect = lambda texts: [[1., 0.] for _ in texts]
    llm.complete_json.return_value = []
    monkeypatch.setattr(paired, "get_llm", lambda: llm)
    monkeypatch.setattr(paired, "answer", lambda *_: ("Unknown", 0, 0))
    for case in [load(30)[18], *load(150)[:3]]:
        row = paired.evaluate(case)
        verify(case, row)
        if case["group"] == "negation":
            assert not row["v1_active"] and not row["v2_active"]
        assert len(row["turns"]) == len(case["turns"])


def test_bounded_extractor_tracks_failures_without_returning_partial_json():
    import pytest
    from evaluation.v2.development import BoundedExtraction
    llm = Mock()
    provider = BoundedExtraction(llm)
    result = llm.http.post.return_value.json
    result.return_value = dict(done=True, done_reason="length", message={"content": "[]"})
    with pytest.raises(RuntimeError, match="token limit"):
        provider.complete_json("input")
    result.return_value = dict(done=True, done_reason="stop", message={"content": "[]"})
    assert provider.complete_json("input") == []
    assert llm.http.post.call_args.kwargs["json"]["options"]["num_predict"] == 512
    assert provider.stats == {"calls": 2, "cutoffs": 1, "failed": 1}
