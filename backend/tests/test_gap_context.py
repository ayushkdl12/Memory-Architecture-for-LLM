from datetime import datetime, timezone
from types import SimpleNamespace

from app.services.context_v2 import assemble_v2_context


def report(day, text="I bought a coffee", session="s1", second=0):
    return {"atom": SimpleNamespace(
        content=text, memory_type="EVENT", session_id=session, is_confirmed=True,
        valid_from=datetime(2023, 11, day, second=second, tzinfo=timezone.utc),
    ), "score": 0.9}


def test_report_dates_distinguish_events_and_ignore_replay_offsets():
    rows = [report(2), report(1), report(1, second=1)]
    block, kept = assemble_v2_context(rows, "How many coffees?")
    assert kept == [rows[1], rows[0]]
    assert block.count("I bought a coffee") == 2
    assert block.index("reported 2023-11-01") < block.index("reported 2023-11-02")


def test_optional_dates_never_evict_evidence():
    rows = [report(2), report(1, "I bought a café latte", "s2")]
    question = "How much did I spend in total?"
    full, _ = assemble_v2_context(rows, question)
    compact = full.replace(" (reported 2023-11-01)", "").replace(" (reported 2023-11-02)", "")
    block, kept = assemble_v2_context(rows, question, byte_budget=len(compact.encode()))
    assert block == compact
    assert len(kept) == 2


def test_single_aggregate_uses_selected_excerpt():
    row = report(1, "I spent $10. What next?")
    row["excerpt"] = "I spent $10."
    block, _ = assemble_v2_context([row], "What is the total?")
    assert "Session 1 (reported 2023-11-01): I spent $10." in block
    assert "What next?" not in block


def test_identical_same_day_reports_keep_distinct_session_provenance():
    rows = [report(1, session="s1"), report(1, session="s2")]
    block, kept = assemble_v2_context(rows, "How many coffees?")
    assert kept == rows
    assert "Session 1" in block and "Session 2" in block


def test_aggregate_instruction_and_utf8_boundary():
    row = report(1, "I spent €12 on lunch.")
    question = "How much did I spend in total?"
    full, _ = assemble_v2_context([row], question)
    header = full.splitlines()[0]
    assert header.endswith("Reply with just the result and unit.")
    compact = header + "\nSession 1: I spent €12 on lunch."
    budget = len(compact.encode())
    assert assemble_v2_context([row], question, byte_budget=budget) == (compact, [row])
    assert assemble_v2_context([row], question, byte_budget=budget - 1) == ("", [])


def test_undated_evidence_remains_distinct_from_the_latest_dated_report():
    unknown = report(1, "I bought tea", session="s3")
    unknown["atom"].valid_from = None
    early, late = report(1), report(2)
    block, kept = assemble_v2_context([unknown, late, early], "How many drinks?")
    assert kept == [early, late, unknown]
    assert block.count("reported 2023-11") == 2
    assert block.endswith("Session 2 (undated): I bought tea")
    assert "oldest to newest" not in block


def test_missing_timestamp_does_not_require_a_date_to_fit():
    row = report(1, "I bought café tickets")
    del row["atom"].valid_from
    question = "How many tickets?"
    block, kept = assemble_v2_context([row], question)
    assert kept == [row] and "(undated)" in block
    assert assemble_v2_context([row], question, byte_budget=len(block.encode())) == (block, kept)
