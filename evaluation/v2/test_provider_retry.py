from types import SimpleNamespace
from unittest.mock import Mock

import httpx
import pytest

from evaluation.v2.compact_extraction import CachedModel


@pytest.mark.parametrize("first", [500, 502, 503, 504, "timeout", 400, 401])
def test_provider_retry(tmp_path, monkeypatch, first):
    sleep = Mock()
    monkeypatch.setattr("time.sleep", sleep)
    attempts = []

    def post(request):
        attempts.append(request.content)
        if len(attempts) == 1:
            if first == "timeout":
                raise httpx.ReadTimeout("timeout", request=request)
            return httpx.Response(first)
        return httpx.Response(200, json={"done": True, "done_reason": "stop",
                                         "message": {"content": "[]"}})

    with httpx.Client(base_url="http://localhost", transport=httpx.MockTransport(post)) as http:
        model = CachedModel(SimpleNamespace(chat_model="test", http=http), tmp_path)
        if first in (400, 401):
            with pytest.raises(httpx.HTTPStatusError):
                model.complete_json("prompt")
            assert model.stats["calls"] == len(attempts) == 1
            sleep.assert_not_called()
        else:
            assert model.complete_json("prompt") == []
            assert attempts[0] == attempts[1]
            assert model.stats["calls"] == len(attempts) == 2
            assert model.stats["provider_retries"] == 1
            assert model.failure is None
            sleep.assert_called_once()


def test_retry_exhaustion_propagates_without_cache(tmp_path, monkeypatch):
    monkeypatch.setattr("time.sleep", Mock())
    http = Mock()
    http.post.side_effect = httpx.ConnectError("offline")
    model = CachedModel(SimpleNamespace(chat_model="test", http=http), tmp_path)
    with pytest.raises(httpx.ConnectError) as error:
        model.complete_json("prompt")
    assert model.failure is error.value
    assert http.post.call_count == model.stats["calls"] == 2
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("both_aborted", [False, True])
def test_repeat_abort_uses_bounded_fallback(tmp_path, monkeypatch, both_aborted):
    import json
    from evaluation.v2.compact_extraction import ExhaustedExtraction

    sleep = Mock()
    monkeypatch.setattr("time.sleep", sleep)
    limits = []

    def post(request):
        payload = json.loads(request.content)
        limits.append(payload["format"]["maxItems"])
        assert ("Do not repeat text." in payload["messages"][0]["content"]) == (len(limits) == 2)
        if len(limits) == 1 or both_aborted:
            return httpx.Response(500, json={"error": "prediction aborted, token repeat limit reached"})
        return httpx.Response(200, json={"done": True, "done_reason": "stop",
                                         "message": {"content": "[]"}})

    with httpx.Client(base_url="http://localhost", transport=httpx.MockTransport(post)) as http:
        model = CachedModel(SimpleNamespace(chat_model="test", http=http), tmp_path)
        if both_aborted:
            with pytest.raises(ExhaustedExtraction):
                model.complete_json("prompt")
            assert not list(tmp_path.iterdir())
            assert model.stats["discarded"] == 1
        else:
            assert model.complete_json("prompt") == []
            assert model.stats["recovered"] == 1
        assert model.stats["repeat_aborts"] == model.stats["cutoffs"] == (2 if both_aborted else 1)
        assert limits == [3, 1]
        assert model.failure is None
        sleep.assert_not_called()
