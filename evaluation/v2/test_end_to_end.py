from datetime import timedelta, timezone

from evaluation.v2.end_to_end import ARMS, clock, report, timeline, timestamp


def test_chronological_session_boundaries_and_context():
    first = "2024/04/10 (Wed) 12:03"
    later = "2024/04/11 (Thu) 15:20"
    turns = list(timeline([later, first], [
        [{"role": "user", "content": "next", "has_answer": True}],
        [{"role": "user", "content": "start"},
         {"role": "assistant", "content": "reply", "has_answer": False},
         {"role": "user", "content": "followup"}],
    ]))
    assert turns == [(1, timestamp(first), "start", ""),
                     (1, timestamp(first) + timedelta(microseconds=2), "followup", "user: start\nassistant: reply"),
                     (0, timestamp(later), "next", "")]
    assert clock(timestamp(first)).now(timezone.utc) == timestamp(first)


def test_only_last_six_prior_messages_are_supplied():
    turns = list(timeline(["2024/05/01 01:00"], [
        [dict(role="user", content=str(i)) for i in range(10)]
    ]))
    assert turns[-1][-1].splitlines() == [f"user: {i}" for i in range(3, 9)]


def test_report_keeps_unknown_and_counts_turns_once():
    q = dict(question_id="example", answer_session_ids=["a"], haystack_session_ids=["a"], answer="blue")
    records = {name: dict(context="", sessions=[], answer="Unknown", turns=5,
                          stats={"requests": 2}) for name in ARMS}
    result = report([(q, records)], {"example"})
    assert result["all"]["Previous"] == [0, 0, 1, 1, 0]
    assert result["user_turns"] == 5 and result["model"]["requests"] == 6
    assert "outside_pilot_and_60" not in result
