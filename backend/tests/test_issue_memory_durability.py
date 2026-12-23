"""Regression tests for durable, fail-closed issue memory. Fixtures only."""
import pytest
from backend.nightshift.issue_memory import IssueMemoryLedger, IssueStatus, issue_fingerprint

def test_line_movement_is_same_finding(tmp_path):
    issue = {"repository": "org/repo", "rule": "python:S1", "component": "repo:src/app.py", "message": "Simplify conditional", "line": 7}
    ledger = IssueMemoryLedger(tmp_path / "ledger.json")
    first = ledger.register(issue)
    ledger.transition(first.id, IssueStatus.VERIFIED)
    issue["line"] = 72
    assert issue_fingerprint(issue) == first.id
    assert ledger.register(issue).id == first.id
    assert not ledger.should_process(first.id)

def test_sonar_key_is_stable_and_repo_scoped():
    issue = {"repository": "a", "key": "AZ-123", "rule": "s1", "line": 5}
    first = issue_fingerprint(issue)
    issue["line"] = 50
    issue["message"] = "Changed text"
    assert issue_fingerprint(issue) == first
    issue["repository"] = "b"
    assert issue_fingerprint(issue) != first

def test_corrupt_ledger_is_not_discarded(tmp_path):
    path = tmp_path / "ledger.json"
    path.write_text('{"issues":', encoding="utf-8")
    with pytest.raises(ValueError, match="corrupt"):
        IssueMemoryLedger(path)
    assert path.read_text(encoding="utf-8") == '{"issues":'

def test_stale_instances_merge_changes_and_keep_history(tmp_path):
    path = tmp_path / "ledger.json"
    a, b = IssueMemoryLedger(path), IssueMemoryLedger(path)
    first = a.register({"rule": "one", "component": "repo:src/a.py", "message": "a"})
    second = b.register({"rule": "two", "component": "repo:src/b.py", "message": "b"})
    a.transition(first.id, IssueStatus.VERIFIED)
    reloaded = IssueMemoryLedger(path)
    assert len(reloaded.records) == 2
    assert reloaded.records[first.id].history[-1]["to"] == "verified"
    assert reloaded.records[second.id].status == "triaged"

def test_existing_lock_fails_closed(tmp_path):
    path = tmp_path / "ledger.json"
    ledger = IssueMemoryLedger(path)
    lock = path.with_name(path.name + ".lock")
    lock.write_text("stale", encoding="utf-8")
    with pytest.raises(RuntimeError, match="locked"):
        ledger.register({"rule": "r", "component": "file.md", "message": "m"})
    assert lock.exists() and not path.exists()

def test_legacy_record_preserved_when_line_moves(tmp_path):
    import hashlib
    import json
    path = tmp_path / "ledger.json"
    issue = {"rule": "python:S100", "component": "repo:src/legacy.py", "message": "old problem", "line": 8}
    old_id = "NSI-" + hashlib.sha256(b"python:s100:repo:src/legacy.py:8").hexdigest()[:12]
    record = {
        "id": old_id, "rule": issue["rule"], "component": issue["component"],
        "message": issue["message"], "line": 8, "risk": "MEDIUM",
        "policy_action": "draft_pr", "status": "verified"
    }
    path.write_text(json.dumps({"issues": {old_id: record}}), encoding="utf-8")
    ledger = IssueMemoryLedger(path)
    issue["line"] = 99
    recovered = ledger.register(issue)
    assert recovered.id == old_id
    assert not ledger.should_process(recovered.id)
    assert len(IssueMemoryLedger(path).records) == 1

def test_new_source_fingerprint_generates_new_issue(tmp_path):
    path = tmp_path / "issues.json"
    ledger = IssueMemoryLedger(path)
    first = ledger.register({
        "rule": "docs:missing-script", "repository": "org/repo",
        "component": "org:README.md", "message": "missing command",
        "source_fingerprint": "before",
    })
    ledger.transition(first.id, IssueStatus.VERIFIED)
    second = ledger.register({
        "rule": "docs:missing-script", "repository": "org/repo",
        "component": "org:README.md", "message": "missing command",
        "source_fingerprint": "after",
    })
    assert first.id != second.id
    assert ledger.should_process(second.id)
    assert len(IssueMemoryLedger(path).records) == 2
