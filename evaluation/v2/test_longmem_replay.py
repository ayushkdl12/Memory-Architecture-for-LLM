import json
from pathlib import Path

from unittest.mock import Mock

import pytest

from evaluation.v2.longmem_replay import ARMS, ReplayProvider, inputs, metrics, summarize


def test_questions_and_references_do_not_enter_history():
    data = dict(question="query", answer="label", haystack_dates=["2025", "2023"],
                haystack_sessions=[[dict(role="user", content="second")],
                                   [dict(role="user", content="first"),
                                    dict(role="assistant", content="suggestion")]])
    assert inputs(data) == ["first", "second"]


def test_scoring_and_paired_summary():
    x = metrics(dict(answer="It was BLUE!", context="blue"), "Blue")
    assert x["f1"] == 0.5 and x["phrase"] and x["coverage"] and not x["exact"]
    y = metrics(dict(answer="Unknown.", context=""), "Blue")
    rows = [dict(group="g", **{a: x if a == "Revised" else y for a in ARMS})]
    assert summarize(rows)["vs_New"] == [1, 0, 50, 50, 50]
    with pytest.raises(ValueError):
        metrics(dict(answer="blue", context="é"*385), "blue")


def test_cache_reuses_identical_requests_without_changing_baseline(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2]/"backend"))

    base, out = tmp_path/"old", tmp_path/"new"
    base.mkdir()
    out.mkdir()
    llm = Mock()
    llm.http.post.return_value.json.return_value = dict(
        done=True, done_reason="stop", message=dict(content=json.dumps([dict(value="blue")]))
    )
    original = ReplayProvider(llm, out, base)
    assert original.complete_json("one")[0]["value"] == "blue"
    new = ReplayProvider(llm, base, out)
    new.complete_json("one")
    new.complete_json("two")
    assert llm.http.post.call_count == 2
    assert new.stats["reused"] == 1
    assert len(list(base.iterdir())) == len(list(out.iterdir())) == 1
