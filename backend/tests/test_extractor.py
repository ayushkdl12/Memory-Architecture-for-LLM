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
        def complete_json(self, prompt, *, schema=None):
            assert "choir rehearses at Flint Hall" in prompt
            return [dict(memory_type="FACT", subject="choir", attribute="rehearsal location",
                         value=value, content="The choir venue is "+value) for value in ("Pearl Hall","Flint Hall")]
    result = MemoryExtractor(Model()).extract("We moved to Pearl Hall. Can you remember that?",
                                               "user: Our choir rehearses at Flint Hall.")
    assert [(a["attribute"],a["value"],a["source_quote"]) for a in result] == [
        ("rehearsal venue","Pearl Hall","We moved to Pearl Hall.")]


def test_trivial_turn_bypasses_model():
    from unittest.mock import Mock
    from app.services.extractor import MemoryExtractor
    model = Mock()
    for message in ["Hi!", "thanks a lot", "okay then", "HMM", "Yep."]:
        assert MemoryExtractor(model).extract(message, "") == []
    model.complete_json.assert_not_called()


def test_explicit_slot_does_not_swallow_another_declaration():
    from app.services.extractor import MemoryExtractor

    class Model:
        def complete_json(self, prompt, *, schema=None):
            return [dict(memory_type="FACT", subject="user", attribute="city",
                         value="Paris", content="Lives in Paris.", source_quote="I live in Paris.")]

    atoms = MemoryExtractor(Model()).extract("I prefer blue for my editor theme. I live in Paris.", "")
    assert [(a["attribute"], a["value"]) for a in atoms] == [("editor theme", "blue"), ("city", "Paris")]


def test_generic_description_uses_grounded_clause_as_reader_text():
    from app.services.extractor import MemoryExtractor

    class Model:
        def complete_json(self, prompt, *, schema):
            assert schema["type"] == "array"
            return [dict(memory_type="FACT", subject="user", attribute="employer",
                         value="Cedar 417", content="The name of my current employer",
                         source_quote="My employer is Cedar 417.")]

    atom, = MemoryExtractor(Model()).extract("My employer is Cedar 417.", "")
    assert atom["content"] == atom["source_quote"] == "My employer is Cedar 417."


def test_named_preference_keeps_full_value_when_model_splits_it():
    from app.services.extractor import MemoryExtractor

    class SplitModel:
        def complete_json(self, prompt, *, schema):
            return [dict(memory_type="PREFERENCE", subject="user", attribute=key,
                         value=v, content=v) for key, v in [("tool", "Oak"), ("tool code", "912")]]

    atoms = MemoryExtractor(SplitModel()).extract("My preferred tool is Oak 912.", "")
    assert [(a["attribute"], a["value"]) for a in atoms] == [("tool", "Oak 912")]
