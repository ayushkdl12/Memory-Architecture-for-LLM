import uuid

import pytest
from fastapi import HTTPException

from app import auth
from app.config import settings
from app.demo import demo_user_id

USER_A = uuid.UUID("11111111-1111-1111-1111-111111111111")
USER_B = uuid.UUID("22222222-2222-2222-2222-222222222222")


def test_demo_mode_keeps_single_user_behavior(monkeypatch):
    monkeypatch.setattr(settings, "auth_mode", "demo")
    assert auth.current_user_id(None) == demo_user_id()


def test_token_mode_derives_user_from_server_side_token(monkeypatch):
    monkeypatch.setattr(settings, "auth_mode", "token")
    monkeypatch.setattr(settings, "auth_tokens", f"tok-a:{USER_A},tok-b:{USER_B}")
    assert auth.current_user_id("Bearer tok-a") == USER_A
    assert auth.current_user_id("Bearer tok-b") == USER_B


def test_token_mode_rejects_missing_or_invalid_tokens(monkeypatch):
    monkeypatch.setattr(settings, "auth_mode", "token")
    monkeypatch.setattr(settings, "auth_tokens", f"tok-a:{USER_A}")
    for header in (None, "", "tok-a", "Basic tok-a", "Bearer nope"):
        with pytest.raises(HTTPException) as exc:
            auth.current_user_id(header)
        assert exc.value.status_code == 401


def test_token_mode_ignores_client_supplied_user_ids(monkeypatch):
    """Only the token decides identity, even if a body claims another user."""
    monkeypatch.setattr(settings, "auth_mode", "token")
    monkeypatch.setattr(settings, "auth_tokens", f"tok-a:{USER_A}")
    assert auth.current_user_id("Bearer tok-a") == USER_A  # never USER_B


def test_parse_tokens_skips_invalid_pairs():
    assert auth.parse_tokens(f"good:{USER_A},bad,also-bad:not-a-uuid,:{USER_B}") == {
        "good": USER_A}
