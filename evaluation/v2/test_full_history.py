from evaluation.v2.full_history import ARMS, history, summarize


def test_transcript_preserves_every_turn_and_ignores_support_labels():
    sessions = [[dict(role="assistant", content="a", has_answer=True),
                 dict(role="user", content="b")], [dict(role="user", content="c")]]
    rows = list(history(["2024/03/12 (Tue) 12:30", "2024/03/13 (Wed) 12:40"], sessions))
    assert [(i, user, text) for i, _, user, text in rows] == [
        (0, False, "Assistant: a"), (0, True, "b"), (1, True, "c")]
    assert rows[0][1] < rows[1][1] < rows[2][1]


def test_full_support_requires_all_sessions():
    q = dict(answer="42", answer_session_ids=["a", "b"], haystack_session_ids=["a", "b", "c"])
    records = {a: dict(context="evidence", sessions=[0, 1] if a == "Current" else [0, 2],
                       answer="42" if a == "Current" else "41") for a in ARMS}
    report = summarize([(q, records)])
    assert report["Current"] == [100, 1, 0, 0, 1]
    assert report["Previous"][-1] == 0
    assert report["vsPrevious"] == [1, 0, 100, 100, 100]
