from unittest.mock import Mock
import json
import pytest

from evaluation.v2.compact_extraction import CachedModel, schema_for


def response(reason, text):
    reply = Mock()
    reply.json.return_value = dict(done=True, done_reason=reason, message=dict(content=text))
    return reply


def test_retry_replaces_partial_and_reuses_only_complete_response(tmp_path):
    llm = Mock(chat_model="local")
    row = dict(memory_type="FACT", subject="user", attribute="city", value="Oslo",
               content="I live in Oslo.", source_quote="I live in Oslo.", priority="HIGH")
    llm.http.post.side_effect = [response("length", '[{"value":"bad"'), response("stop", json.dumps([row]))]
    model = CachedModel(llm, tmp_path)
    assert model.complete_json("p", schema={}) == [row]
    assert model.complete_json("p", schema={}) == [row]
    assert model.stats["cutoffs"] == model.stats["recovered"] == model.stats["reused"] == 1
    calls = [c.kwargs["json"] for c in llm.http.post.call_args_list]
    assert [(c["format"]["maxItems"], c["options"]["num_predict"]) for c in calls] == [(3, 512), (1, 1024)]


def test_fail_closed_and_no_negative_cache(tmp_path):
    llm = Mock(chat_model="local")
    llm.http.post.side_effect = [response("length", "[]"), response("stop", "[{}]")]
    model = CachedModel(llm, tmp_path)
    with pytest.raises(RuntimeError, match="after retry"):
        model.complete_json("p")
    assert model.failure is None and model.stats["discarded"] == 1 and not list(tmp_path.iterdir())


def test_v2_provenance_and_cache_separation(tmp_path):
    llm = Mock(chat_model="local")
    llm.http.post.return_value = response("stop", "[]")
    model = CachedModel(llm, tmp_path)
    assert model.complete_json("p", schema={}) == model.complete_json("p") == []
    assert llm.http.post.call_count == 2
    assert {"status", "polarity", "source_quote"} <= set(schema_for(True, 2)["items"]["required"])


def test_compact_format_keeps_rules_and_message_and_reuses_quote(tmp_path):
    llm = Mock(chat_model="local")
    row = dict(memory_type="EVENT", subject="user", attribute="purchase", value="€25",
               source_quote="I spent €25.", priority="MEDIUM")
    llm.http.post.return_value = response("stop", json.dumps([row]))
    prompt = "Extract. Your entire response must be verbose.\nRules:\nDo not infer.\nCurrent user message: I spent €25."
    result = CachedModel(llm, tmp_path).complete_json(prompt, schema={})
    assert result[0]["content"] == row["source_quote"]
    sent = llm.http.post.call_args.kwargs["json"]["messages"][0]["content"]
    assert "verbose" not in sent
    assert sent.endswith("Rules:\nDo not infer.\nCurrent user message: I spent €25.")


def test_skip_only_covered_simple_turns_and_reset_between_messages(tmp_path):
    llm = Mock(chat_model="local")
    row = dict(memory_type="FACT", subject="user", attribute="city", value="Oslo",
               source_quote="I live in Oslo.", priority="HIGH")
    llm.http.post.return_value = response("stop", json.dumps([row]))
    model = CachedModel(llm, tmp_path)
    model.begin_turn("I live in Oslo. Where is it?", lambda text: text.endswith("?"))
    assert model.complete_json("first", schema={})
    assert model.complete_json("repeat", schema={}) == []
    assert model.stats["avoided_passes"] == 1 and llm.http.post.call_count == 1
    model.begin_turn("I live in Oslo. I work in Bergen.", lambda text: False)
    assert model.complete_json("next", schema={})
    assert model.complete_json("followup", schema={})
    assert llm.http.post.call_count == 3


def test_keep_passes_for_ambiguous_or_compound_messages():
    from evaluation.v2.compact_extraction import fully_covered
    row = dict(value="12", source_quote="12")
    for text in ("I ran 12 and walked home.", "I ran 12 on May 5.", "I ran 8."):
        assert not fully_covered([text], [row])


def test_require_distinct_grounded_matches():
    from evaluation.v2.compact_extraction import fully_covered
    clauses = ["I ran 12 miles.", "I swam 12 laps."]
    repeated = dict(value="12", source_quote="12")
    unrelated = dict(value="15", source_quote="15")
    assert not fully_covered(clauses, [repeated, unrelated])
    assert not fully_covered(clauses[:1], [dict(value="2", source_quote="12 miles")])
    assert not fully_covered([], [])
    assert not fully_covered(clauses[:1], [dict(value="", source_quote="")])
    assert fully_covered(clauses, [dict(value="12", source_quote=q) for q in reversed(clauses)])


def test_retry_then_normal_turn_matches_cache(tmp_path):
    llm = Mock(chat_model="local")
    row = dict(memory_type="FACT", subject="user", attribute="city", value="Oslo",
               source_quote="I live in Oslo.", priority="HIGH")
    ok = response("stop", json.dumps([row]))
    llm.http.post.side_effect = [response("length", "["), ok, response("stop", "[]"), ok]
    for _ in range(2):
        model = CachedModel(llm, tmp_path)
        model.begin_turn("I live in Oslo.", lambda _: False)
        assert model.complete_json("retried", schema={})
        assert model.complete_json("check again", schema={}) == []
        assert model.stats["avoided_passes"] == 0
        model.begin_turn("I live in Oslo.", lambda _: False)
        assert model.complete_json("ordinary", schema={})
        assert model.complete_json("already done", schema={}) == []
        assert model.stats["avoided_passes"] == 1
    assert llm.http.post.call_count == 4
