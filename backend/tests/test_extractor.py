from app.services.extractor import _normalize_atom


def test_normalize_atom_valid():
    raw = {
        "memory_type": "PREFERENCE",
        "category": "language",
        "subject": "user",
        "attribute": "language",
        "value": "Node.js",
        "content": "User prefers Node.js.",
        "priority": "high",
        "confidence_score": "0.87",
    }
    atom = _normalize_atom(raw)
    assert atom["memory_type"] == "PREFERENCE"
    assert atom["priority"] == "HIGH"
    assert atom["confidence_score"] == 0.87


def test_normalize_atom_rejects_missing_fields():
    assert _normalize_atom({"memory_type": "FACT"}) is None
    assert _normalize_atom({"memory_type": "FACT", "subject": "u", "attribute": "a"}) is None


def test_normalize_atom_rejects_bad_type():
    assert _normalize_atom({"memory_type": "WIZARD", "subject": "u",
                            "attribute": "a", "value": "v", "content": "c"}) is None


def test_priority_defaults_to_distinct_confidence():
    for priority, expected in [("CRITICAL", 0.98), ("HIGH", 0.9),
                               ("MEDIUM", 0.75), ("LOW", 0.5)]:
        atom = _normalize_atom({
            "memory_type": "FACT", "category": "c", "subject": "s",
            "attribute": "a", "value": "v", "content": "c",
            "priority": priority,
        })
        assert atom["priority"] == priority
        assert atom["confidence_score"] == expected, (
            f"{priority} should default to {expected}"
        )


def test_llm_confidence_still_wins_over_priority_default():
    atom = _normalize_atom({
        "memory_type": "FACT", "category": "c", "subject": "s",
        "attribute": "a", "value": "v", "content": "c",
        "priority": "HIGH", "confidence_score": 0.6,
    })
    assert atom["confidence_score"] == 0.6


def test_mixed_correction_uses_prior_context_and_current_evidence():
    from app.services.extractor import MemoryExtractor
    class Model:
        def complete_json(self, prompt):
            assert "choir rehearses at Flint Hall" in prompt
            return [dict(memory_type="FACT", subject="choir", attribute="rehearsal location",
                         value=value, content="The choir venue is "+value) for value in ("Pearl Hall","Flint Hall")]
    result = MemoryExtractor(Model()).extract("We moved to Pearl Hall. Can you remember that?",
                                               "user: Our choir rehearses at Flint Hall.")
    assert [(a["attribute"],a["value"],a["source_quote"]) for a in result] == [
        ("rehearsal venue","Pearl Hall","We moved to Pearl Hall.")]
