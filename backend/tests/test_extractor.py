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


def test_other_person_preference_keeps_subject_separate():
    from app.services.extractor import MemoryExtractor

    class SplitModel:
        def complete_json(self, prompt, *, schema):
            return [dict(memory_type="PREFERENCE", subject="user", attribute="editor",
                         value="Juniper 456", content="My colleague prefers Juniper 456",
                         source_quote="My colleague's preferred editor is Juniper 456.")]

    atoms = MemoryExtractor(SplitModel()).extract("My colleague's preferred editor is Juniper 456.", "")
    assert [(a["subject"], a["attribute"], a["value"]) for a in atoms] == [("colleague", "editor", "Juniper 456")]


def test_named_preference_keeps_full_value_when_model_splits_it():
    from app.services.extractor import MemoryExtractor

    class SplitModel:
        def complete_json(self, prompt, *, schema):
            return [dict(memory_type="PREFERENCE", subject="user", attribute=key,
                         value=v, content=v) for key, v in [("tool", "Oak"), ("tool code", "912")]]

    atoms = MemoryExtractor(SplitModel()).extract("My preferred tool is Oak 912.", "")
    assert [(a["attribute"], a["value"]) for a in atoms] == [("tool", "Oak 912")]


def test_withdrawal_is_distinct_from_uncertainty_and_negative_preference():
    from app.services.extractor import MemoryExtractor, is_withdrawal

    assert MemoryExtractor(None).extract("I retract my last answer.", "") == []
    assert is_withdrawal("That is no longer accurate.")
    assert not is_withdrawal("I don't like loud music.")
    assert not is_withdrawal("I might change my answer.")
    assert not is_withdrawal("Is that no longer true?")
    assert not is_withdrawal("That is no longer true. My location is Denver.")


def test_secondary_value_preserves_identifier_without_storing_pronoun():
    from app.services.extractor import MemoryExtractor

    atoms = MemoryExtractor(None).extract(
        "I still prefer it, and my alternative is River Hall 732.", ""
    )
    assert [(a["attribute"], a["value"]) for a in atoms] == [("alternative", "River Hall 732")]
    assert atoms[0]["source_quote"] == "my alternative is River Hall 732."


def test_nondisclosure_cannot_become_a_fact_or_swallow_a_declaration():
    from app.services.extractor import MemoryExtractor

    extractor = MemoryExtractor(None)
    assert extractor.extract("I haven't shared those details yet.", "") == []
    atom, = extractor.extract("I never told you that. My studio is Harbor House.", "")
    assert atom["value"] == "Harbor House"


def test_normalize_composite_atom_valid():
    """Test that COMPOSITE atoms with valid structure are normalized."""
    from app.services.extractor import _normalize_atom, COMPOSITE_TEMPLATES
    for stype, schema in COMPOSITE_TEMPLATES.items():
        # Build a minimal valid structure
        if stype == "contact":
            structure = {"name": "John Doe", "email": "john@example.com"}
        elif stype == "address":
            structure = {"street": "123 Main St", "city": "Springfield"}
        elif stype == "project":
            structure = {"name": "Project Alpha", "status": "active"}
        elif stype == "event":
            structure = {"title": "Meeting", "date": "2026-06-15T10:00:00"}
        else:
            continue

        raw = {
            "memory_type": "COMPOSITE",
            "category": stype,
            "subject": "user",
            "attribute": stype,
            "value": f"{stype} summary",
            "content": f"User has a {stype}: {structure}",
            "priority": "HIGH",
            "confidence_score": 0.9,
            "structure": structure,
            "structure_type": stype,
        }
        atom = _normalize_atom(raw)
        assert atom is not None, f"Failed for {stype}"
        assert atom["memory_type"] == "COMPOSITE"
        # Structure is stored in the canonical {"type": ..., ...fields} form.
        assert atom["structure"] == {"type": stype, **structure}
        assert atom["structure_type"] == stype


def test_normalize_composite_atom_rejects_missing_structure():
    """Test that COMPOSITE atoms without structure are rejected."""
    from app.services.extractor import _normalize_atom
    raw = {
        "memory_type": "COMPOSITE",
        "category": "contact",
        "subject": "user",
        "attribute": "contact",
        "value": "John Doe",
        "content": "Contact info",
        "priority": "HIGH",
    }
    assert _normalize_atom(raw) is None


def test_normalize_composite_atom_rejects_invalid_structure_type():
    """Test that COMPOSITE atoms with invalid structure_type are rejected."""
    from app.services.extractor import _normalize_atom
    raw = {
        "memory_type": "COMPOSITE",
        "category": "contact",
        "subject": "user",
        "attribute": "contact",
        "value": "John Doe",
        "content": "Contact info",
        "priority": "HIGH",
        "structure": {"name": "John"},
        "structure_type": "invalid_type",
    }
    assert _normalize_atom(raw) is None


def test_composite_type_in_allowed_types():
    """Test that COMPOSITE is in ALLOWED_TYPES."""
    from app.services.extractor import ALLOWED_TYPES
    assert "COMPOSITE" in ALLOWED_TYPES


def test_normalize_composite_accepts_type_discriminator():
    from app.services.extractor import normalize_composite
    out = normalize_composite({"type": "contact", "name": " Ada Lovelace ",
                               "email": "ada@example.com"})
    assert out == {"type": "contact", "name": "Ada Lovelace",
                   "email": "ada@example.com"}


def test_normalize_composite_prefers_explicit_structure_type():
    from app.services.extractor import normalize_composite
    out = normalize_composite({"type": "event", "street": " 1 Main St ", "city": "Springfield"},
                              structure_type="address")
    assert out == {"type": "address", "street": "1 Main St", "city": "Springfield"}


def test_normalize_composite_drops_undeclared_and_coerces_scalars():
    from app.services.extractor import normalize_composite
    out = normalize_composite({"type": "project", "name": "Alpha", "status": "active",
                               "bogus": "drop me", "deadline": 20260630,
                               "tags": ["a", "", 3]})
    assert out == {"type": "project", "name": "Alpha", "status": "active",
                   "deadline": "20260630", "tags": ["a", "3"]}


def test_normalize_composite_preserves_nested_objects():
    from app.services.extractor import normalize_composite
    out = normalize_composite({"type": "contact", "name": "Ada",
                               "address": {"street": "1 Main St", "city": "Eugene"}})
    assert out["address"] == {"street": "1 Main St", "city": "Eugene"}


def test_normalize_composite_rejects_invalid_inputs():
    from app.services.extractor import normalize_composite
    assert normalize_composite(None) is None
    assert normalize_composite({}) is None
    assert normalize_composite({"name": "no discriminator"}) is None
    assert normalize_composite({"type": "unknown", "name": "x"}) is None
    assert normalize_composite({"type": "address", "street": "only street"}) is None


def test_normalize_atom_stores_canonical_composite():
    from app.services.extractor import _normalize_atom
    atom = _normalize_atom({
        "memory_type": "COMPOSITE", "subject": "user", "attribute": "contact",
        "value": "Ada - ada@example.com", "content": "User's contact is Ada.",
        "source_quote": "Ada is my contact at ada@example.com",
        "priority": "HIGH", "structure_type": "contact",
        "structure": {"name": "Ada", "email": "ada@example.com", "junk": 1},
    })
    assert atom is not None
    assert atom["structure"] == {"type": "contact", "name": "Ada",
                                 "email": "ada@example.com"}
    assert atom["structure_type"] == "contact"


def test_normalize_atom_accepts_structured_value_fallback():
    from app.services.extractor import _normalize_atom
    atom = _normalize_atom({
        "memory_type": "COMPOSITE", "subject": "project", "attribute": "project",
        "value": "Alpha - active", "content": "Project Alpha is active.",
        "source_quote": "Project Alpha is active", "priority": "MEDIUM",
        "structured_value": {"type": "project", "name": "Alpha", "status": "active"},
    })
    assert atom is not None
    assert atom["structure_type"] == "project"
    assert atom["structure"]["name"] == "Alpha"
