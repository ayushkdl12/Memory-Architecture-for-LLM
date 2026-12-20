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
