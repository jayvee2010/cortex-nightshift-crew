"""Synthetic morning report checks; not live provider evidence."""
import pytest
from backend.nightshift.morning_report import build_morning_report, load_run_log


def test_draft_proposals_are_not_marked_sonar_verified():
    entries = [{
        "cycle_id": "NS-test", "timestamp": "2026-12-23T00:00:00Z",
        "status": "ok", "omega": {"status": "completed", "dispatched": True},
        "remediation": {
            "status": "executed", "processed": 2,
            "outcomes": [
                {"status": "draft_pr_opened_sonar_pending", "pr_opened": True, "branch": "nightshift/fix-123"},
                {"status": "blocked_critical_risk", "pr_opened": False},
            ]
        }
    }]
    report = build_morning_report(entries)
    assert report["remediation_attempted"] == 2
    assert report["remediation_draft_prs"] == 1
    assert report["remediation_blocked"] == 1
    assert report["sonar_verified_fixes"] == 0
    assert "Exact-revision SonarQube verified fixes | 0" in report["markdown"]


def test_report_reader_fails_closed_on_invalid_json(tmp_path):
    path = tmp_path / "runs.jsonl"
    path.write_text('{"cycle_id":"ok"}\n{', encoding="utf-8")
    with pytest.raises(ValueError, match="Corrupt"):
        load_run_log(path)
    assert path.read_text(encoding="utf-8").endswith("{")
