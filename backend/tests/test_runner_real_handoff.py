"""Process-step remediation integration fixtures; no live AI, Sonar, Git or Tirion."""
import json
from pathlib import Path
from unittest.mock import patch

from backend.nightshift.runner import run_single_cycle


class CompletedOmega:
    def dispatch_cycle(self, goal, **kwargs):
        return {"dispatched": True, "status": "completed", "trace_id": "fixture-trace"}


def test_completed_omega_dispatch_hands_sonar_to_remediation_once(tmp_path: Path):
    calls = []
    sonar = {
        "project_key": "project", "quality_gate": "OK", "open_issues": 1,
        "error": None,
        "top_issues": [{"rule": "S111", "component": "project:src/code.py", "message": "safe"}],
    }

    def remediation_runner(snapshot, repo, ledger, *, execute):
        calls.append((snapshot, repo, ledger, execute))
        return {"status": "executed", "processed": 1, "outcomes": [{"status": "blocked_critical_risk", "pr_opened": False}]}

    checkpoint = tmp_path / "checkpoint.json"
    log = tmp_path / "run.jsonl"
    report = tmp_path / "report.md"
    with patch("backend.nightshift.runner.fetch_sonar_status", return_value=sonar), patch(
        "backend.nightshift.runner.get_integration_status", return_value={}
    ):
        result = run_single_cycle(
            service="fixture-target", checkpoint_path=checkpoint, log_path=log, report_path=report,
            omega_bridge=CompletedOmega(), enable_tirion=True, enable_remediation=True,
            remediation_repo=tmp_path, remediation_ledger_path=tmp_path / "issues.json",
            remediation_runner=remediation_runner,
        )

    assert len(calls) == 1
    assert calls[0][3] is True
    assert result["remediation"]["processed"] == 1
    assert result["tirion"]["status"] == "delegated_to_remediation"
    assert json.loads(checkpoint.read_text())["cycle_complete"] is True


def test_uncertain_external_action_after_crash_never_reexecutes(tmp_path: Path):
    checkpoint = tmp_path / "checkpoint.json"
    state = {
        "cycle_id": "NS-uncertain", "started_at": "2026-12-23T00:00:00Z",
        "service": "fixture-target", "completed_steps": [
            "telemetry_audit", "policy_check", "omega_dispatch", "tirion_handoff"
        ], "cycle_complete": False, "audit": {"status": "ok", "summary": "Before crash"},
        "omega": {"dispatched": True, "status": "completed"},
        "tirion": {"status": "delegated_to_remediation", "executed": False},
        "sonarqube": {"quality_gate": "OK", "open_issues": 1, "top_issues": []},
        "integrations": {}, "remediation": {"status": "in_progress"},
    }
    checkpoint.write_text(json.dumps(state), encoding="utf-8")
    calls = []
    def no_retry(*args, **kwargs):
        calls.append(True)
        raise AssertionError("Uncertain action should not be replayed")
    result = run_single_cycle(
        checkpoint_path=checkpoint, log_path=tmp_path / "run.jsonl",
        report_path=tmp_path / "report.md", omega_bridge=CompletedOmega(),
        enable_tirion=True, enable_remediation=True, remediation_repo=tmp_path,
        remediation_ledger_path=tmp_path / "issues.json", remediation_runner=no_retry,
    )
    assert calls == []
    assert result["status"] == "degraded"
    assert result["remediation"]["status"] == "blocked_uncertain_previous_attempt"
    assert result["resumed_from_checkpoint"] is True

def test_uncertain_omega_dispatch_never_retries(tmp_path: Path):
    checkpoint = tmp_path / "checkpoint.json"
    state = {
        "cycle_id": "NS-omega-uncertain",
        "started_at": "2026-12-23T00:00:00Z",
        "service": "fixture-target",
        "completed_steps": ["telemetry_audit", "policy_check"],
        "cycle_complete": False,
        "audit": {"status": "ok", "summary": "Before crash"},
        "integrations": {},
        "omega": {"dispatched": False, "status": "in_progress"},
        "tirion": {"status": "skipped_disabled", "executed": False},
        "sonarqube": {"quality_gate": "UNKNOWN", "top_issues": []},
    }
    checkpoint.write_text(json.dumps(state), encoding="utf-8")
    class NoRepeatOmega:
        def dispatch_cycle(self, *args, **kwargs):
            raise AssertionError("Do not rerun an uncertain dispatch")
    entry = run_single_cycle(
        checkpoint_path=checkpoint, log_path=tmp_path / "run.jsonl",
        report_path=tmp_path / "report.md", omega_bridge=NoRepeatOmega(),
        enable_tirion=False,
    )
    assert entry["omega"]["status"] == "blocked_uncertain_previous_dispatch"
    assert entry["status"] == "degraded"
    assert entry["resumed_from_checkpoint"] is True

def test_uncertain_standalone_tirion_never_retries(tmp_path: Path):
    checkpoint = tmp_path / "checkpoint.json"
    state = {
        "cycle_id": "NS-tirion-uncertain", "started_at": "2026-12-23T00:00:00Z",
        "service": "fixture-target", "completed_steps": [
            "telemetry_audit", "policy_check", "omega_dispatch"
        ], "cycle_complete": False,
        "audit": {"status": "ok", "summary": "Before crash"},
        "integrations": {}, "omega": {"dispatched": True, "status": "completed"},
        "tirion": {"status": "in_progress", "executed": False},
        "sonarqube": {"quality_gate": "UNKNOWN", "top_issues": []}
    }
    checkpoint.write_text(json.dumps(state), encoding="utf-8")
    with patch("backend.nightshift.runner.run_tirion_prompt") as worker:
        entry = run_single_cycle(
            checkpoint_path=checkpoint, log_path=tmp_path / "run.jsonl",
            report_path=tmp_path / "report.md", omega_bridge=CompletedOmega(),
            enable_tirion=True
        )
    worker.assert_not_called()
    assert entry["status"] == "degraded"
    assert entry["tirion"]["status"] == "blocked_uncertain_previous_handoff"
    assert entry["resumed_from_checkpoint"] is True
