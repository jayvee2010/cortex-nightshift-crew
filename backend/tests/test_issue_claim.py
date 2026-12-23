"""Concurrency safety fixtures; serialized write lock prevents duplicate claims."""
from backend.nightshift.issue_memory import IssueMemoryLedger, IssueStatus


def test_only_one_worker_can_claim_same_finding(tmp_path):
    path = tmp_path / "issues.json"
    a, b = IssueMemoryLedger(path), IssueMemoryLedger(path)
    item = {"key": "AZ123", "project": "project1", "rule": "python:S11",
            "component": "project1:src/foo.py", "message": "Fix this"}
    record = a.register(item)
    assert a.claim(record.id) is True
    assert b.claim(record.id) is False
    assert IssueMemoryLedger(path).records[record.id].status == IssueStatus.FIXING.value


def test_claim_history_survives_restart(tmp_path):
    path = tmp_path / "issues.json"
    ledger = IssueMemoryLedger(path)
    rec = ledger.register({"rule": "docs:bad", "component": "p:README.md", "message": "bad command"})
    assert ledger.claim(rec.id) is True
    history = IssueMemoryLedger(path).records[rec.id].history
    assert [event["to"] for event in history][-2:] == ["triaged", "fixing"]
    assert not ledger.should_process(rec.id)
