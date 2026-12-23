"""Fixtures for opt-in real finding handoff; no external tools or Sonar API calls."""
from pathlib import Path

from backend.nightshift.runner import review_sonar_findings


def _sonar():
    return {
        "quality_gate": "OK",
        "error": None,
        "project_key": "org_target",
        "open_issues": 1,
        "top_issues": [{"key": "A1", "rule": "python:S123", "component": "org_target:src/foo.py", "message": "Fix", "line": 2}],
    }


def test_refuses_unknown_or_failed_sonar(tmp_path: Path):
    called = []
    def worker(*a, **kw):
        called.append(a)
        return {}
    sonar = _sonar()
    sonar["quality_gate"] = "UNKNOWN"
    result = review_sonar_findings(sonar, tmp_path, tmp_path / "ledger.json", execute=True, remediator=worker)
    assert result["status"] == "blocked_sonar_unavailable"
    assert not called


def test_preview_does_not_write_ledger(tmp_path: Path):
    (tmp_path / ".git").mkdir()
    seen = []
    def worker(issue, **kwargs):
        seen.append((issue, kwargs))
        return {"status": "dry_run_ready", "pr_opened": False}
    ledger = tmp_path / "ledger.json"
    result = review_sonar_findings(_sonar(), tmp_path, ledger, remediator=worker)
    assert result["status"] == "preview"
    assert result["processed"] == 1
    assert seen[0][1]["dry_run"] is True
    assert seen[0][1]["ledger"] is None
    assert seen[0][0]["repository"] == "org_target"
    assert not ledger.exists()


def test_execute_passes_persistent_ledger(tmp_path: Path):
    (tmp_path / ".git").mkdir()
    called = []
    def worker(issue, **kwargs):
        called.append(kwargs)
        return {"status": "blocked_critical_risk", "pr_opened": False}
    path = tmp_path / "issues.json"
    result = review_sonar_findings(_sonar(), tmp_path, path, execute=True, remediator=worker)
    assert result["status"] == "executed"
    assert called[0]["dry_run"] is False
    assert called[0]["ledger"].path == path


def test_missing_checkout_blocks_side_effects(tmp_path: Path):
    result = review_sonar_findings(_sonar(), tmp_path, tmp_path / "ledger.json", execute=True)
    assert result["status"] == "blocked_target_checkout_missing"
