from unittest.mock import Mock
import pytest
from evaluation.v2 import idle_replay as queue


@pytest.mark.parametrize("processes,gpu,models,expected", [
    ("123", "0,7800,8192", [], False),
    ("", "65,7800,8192", [], False),
    ("", "1,5000,8192", [], False),
    ("", "0,7800,8192", ["busy"], False),
    ("", "2,7800,8192", [], True),
])
def test_idle_requires_all_signals(monkeypatch, processes, gpu, models, expected):
    monkeypatch.setattr(queue.sp, "check_output", Mock(side_effect=[processes, gpu]))
    monkeypatch.setattr(queue, "request", lambda endpoint: {"models": models})
    assert queue.idle([123]) is expected


def test_seed_only_successful_requests_and_keep_candidate_progress(tmp_path, monkeypatch):
    source = tmp_path / "old/e2e-aaaaaaaaaa"
    target = tmp_path / "new/e2e-bbbbbbbbbb"
    (source/"requests").mkdir(parents=True)
    target.parent.mkdir()
    for name in ("external1219", "fresh1219"):
        (source.parent/name).mkdir()
        queue.save(source.parent/name/"manifest.json", {})
    data = source.parent/"longmemeval_s_cleaned.json"
    queue.save(data, [])
    monkeypatch.setattr(queue, "DATA", queue.digest(data))
    queue.save(source/"manifest.json", dict(commit="a"*40, previous=queue.BASE,
                                          dataset=queue.DATA, ids=list(range(133))))
    queue.save(source/"summary.json", dict(all=dict(n=133)))
    for i in range(399):
        (source/f"case-{i}.json").touch()
    good = "0"*64 + ".cache"
    queue.save(source/"requests"/good, dict(rows=[], retry=False))
    queue.save(source/"requests"/("1"*64+".cache"), dict(rows=None, retry=False))
    assert queue.seed(source, target, "b"*40) == 1
    assert not list(target.glob("case-*.json"))
    assert queue.read(target/"requests"/good)["rows"] == []
    queue.save(target/"case-0.json", {"answer": "keep"})
    assert queue.seed(source, target, "b"*40) == 0
    assert queue.read(target/"case-0.json")["answer"] == "keep"
    with pytest.raises(RuntimeError, match="mix"):
        queue.seed(source, target, "c"*40)


def test_compare_rejects_different_protocol_before_reading_answers(tmp_path):
    tmp_path = tmp_path / "candidate"
    tmp_path.mkdir()
    queue.save(tmp_path/"manifest.json", dict(commit="b", ids=["q"]))
    queue.save(tmp_path.parent/"longmemeval_s_cleaned.json", [])
    old = tmp_path/"old"
    old.mkdir()
    queue.save(old/"manifest.json", dict(commit="a", ids=["other"]))
    with pytest.raises(ValueError, match="protocol"):
        queue.compare(old, old, tmp_path)
