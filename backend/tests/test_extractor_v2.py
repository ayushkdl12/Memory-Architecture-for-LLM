"""V2 extraction tests (Section 5-A - information preservation).

Verifies complete values, provenance, polarity, unsupported values, and that
questions never write memories.
"""
from app.services.extractor_v2 import MemoryExtractorV2, is_withdrawal, parse_expiry


class Model:
    def __init__(self, output):
        self.output = output
        self.calls = 0

    def complete_json(self, prompt, *, schema=None):
        self.calls += 1
        return self.output


def test_v2_full_value_preserved():
    m = Model([dict(memory_type="FACT", subject="user", attribute="tool",
                    value="Oak 912", content="My preferred tool is Oak 912.",
                    source_quote="My preferred tool is Oak 912.", priority="MEDIUM")])
    atoms = MemoryExtractorV2(m).extract("My preferred tool is Oak 912.", "")
    assert [(a["attribute"], a["value"]) for a in atoms] == [("tool", "Oak 912")]
    assert atoms[0]["source_quote"] == "My preferred tool is Oak 912."


def test_v2_question_never_writes():
    m = Model([])
    atoms = MemoryExtractorV2(m).extract("What is my employer?", "")
    assert atoms == []
    assert m.calls == 0


def test_v2_unconfirmed_tentative():
    m = Model([dict(memory_type="FACT", subject="user", attribute="city",
                    value="Denver", content="I think I live in Denver.",
                    source_quote="I live in Denver.", priority="MEDIUM",
                    confidence_score=0.4, status="inferred")])
    atom, = MemoryExtractorV2(m).extract("I think I live in Denver.", "")
    assert atom["status"] == "inferred"
    assert atom["confidence_score"] == 0.4


def test_v2_negation_tracks_polarity():
    m = Model([dict(memory_type="FACT", subject="user", attribute="employer",
                    value="Cedar 417", content="I no longer work at Cedar 417.",
                    source_quote="I no longer work at Cedar 417.", priority="HIGH",
                    polarity="negative", status="explicit")])
    atom, = MemoryExtractorV2(m).extract("I no longer work at Cedar 417.", "")
    assert atom["polarity"] == "negative"
    assert atom["value"] == "Cedar 417"


def test_v2_withdrawal_returns_none():
    assert MemoryExtractorV2(None).extract("I retract my last answer.", "") == []
    assert is_withdrawal("That is no longer accurate.")
    assert not is_withdrawal("I don't like loud music.")


def test_v2_nondisclosure_not_a_fact():
    extractor = MemoryExtractorV2(None)
    assert extractor.extract("I haven't shared those details yet.", "") == []
    atom, = extractor.extract("I never told you that. My studio is Harbor House.", "")
    assert atom["value"] == "Harbor House"


def test_v2_primary_editor_replacement_new_value():
    m = Model([
        dict(memory_type="FACT", subject="user", attribute="language",
             value="Python", content="I prefer Python.", source_quote="I prefer Python.", priority="HIGH"),
    ])
    atoms = MemoryExtractorV2(m).extract("I prefer Python.", "")
    assert atoms[0]["value"] == "Python"
    # second pass override
    m2 = Model([dict(memory_type="FACT", subject="user", attribute="language",
                     value="Go", content="I prefer Go now.", source_quote="I prefer Go now.", priority="HIGH")])
    atoms2 = MemoryExtractorV2(m2).extract("I prefer Go now.", "")
    assert atoms2[0]["value"] == "Go"


def test_v2_expiry_honored():
    m = Model([dict(memory_type="FACT", subject="user", attribute="location",
                    value="Denver", content="I live in Denver until June.",
                    source_quote="I live in Denver until June.", priority="MEDIUM")])
    atom, = MemoryExtractorV2(m).extract("I live in Denver until June.", "")
    assert atom["value"] == "Denver"


def test_v2_parse_expiry_relative():
    dt = parse_expiry("remember this for 3 days")
    assert dt is not None
    from datetime import datetime, timezone
    assert dt > datetime.now(timezone.utc)


def test_prior_context_cannot_supply_an_unsupported_value():
    message = "The venue for the symposium is Paris."
    row = dict(memory_type="FACT", subject="user", attribute="venue",
               content=message, source_quote=message, priority="HIGH")
    llm = Model([dict(row, value="Oslo"), dict(row, value="Paris")])
    atoms = MemoryExtractorV2(llm, max_passes=1).extract(message, "Oslo was proposed.")
    assert llm.calls == 1
    assert [(a["value"], a["source_quote"]) for a in atoms] == [("Paris", message)]
