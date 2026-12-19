from types import SimpleNamespace

import pytest

from app.services.context_v2 import assemble_v2_context
from app.services.extractor_v2 import _explicit_slot


def record(text):
    return {"atom": SimpleNamespace(**_explicit_slot(text), is_confirmed=True, valid_from=None)}


def test_lookup_keeps_whole_value_and_correct_owner():
    mine = record("My workshop is Élan 012.")
    peer = record("My friend's workshop is Ridge 34.")
    block, kept = assemble_v2_context([peer, mine], "What is my workshop?")
    assert block == ("Current record for the user\nProperty: workshop\n"
                     "Value: Élan 012\nSource: My workshop is Élan 012.")
    assert [r["atom"] for r in kept] == [mine["atom"]]
    assert assemble_v2_context([mine], "What is my workshop?", byte_budget=10) == ("", [])


@pytest.mark.parametrize("question", ["What was my workshop?", "What is my friend's workshop?",
                                      "What is my workshop and address?"])
def test_no_focus_for_other_questions(question):
    block, _ = assemble_v2_context([record("My workshop is Vale 30.")], question)
    assert "Value:" not in block


def test_declaration_required():
    row = record("I prefer Copper 04 for my notebook.")
    query = "Which notebook do I prefer?"
    assert "Property: preferred notebook\nValue: Copper 04\n" in assemble_v2_context([row], query)[0]
    assert "Value:" not in assemble_v2_context([row, row], query)[0]
    row["atom"].is_confirmed = False
    assert "unconfirmed" in assemble_v2_context([row], query)[0]
    row["atom"].is_confirmed = True
    row["atom"].content = "[negated] " + row["atom"].content
    assert "[negated]" in assemble_v2_context([row], query)[0]
    row["atom"].source_quote = None
    assert "Value:" not in assemble_v2_context([row], query)[0]


def test_goal_owner_and_whole_record_budget(monkeypatch):
    from app.services.context_v2 import settings
    assert _explicit_slot("My training goal is 25 miles.")["subject"] == "user"
    monkeypatch.setattr(settings, "context_char_budget", 100)
    row = record("My workshop is North " + "9" * 100 + ".")
    assert assemble_v2_context([row], "What is my workshop?") == ("", [])
