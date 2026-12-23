"""Unit tests for CORTEX Night Shift hackathon integration."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

from backend.nightshift.morning_report import build_morning_report, write_morning_report
from backend.nightshift.omega_bridge import OmegaNightShiftBridge, get_integration_status
from backend.nightshift.runner import _resolve_repo_path, run_single_cycle
from backend.nightshift.sonarqube_client import fetch_sonar_status
from backend.nightshift.tirion_worker import _sanitize_prompt, run_tirion_prompt


def test_integration_status_exposes_no_secrets(monkeypatch):
    monkeypatch.setenv("OMEGA_BEARER_TOKEN", "super-secret-omega-token")
    monkeypatch.setenv("SONAR_TOKEN", "super-secret-sonar-token")
    status = get_integration_status()
    rendered = json.dumps(status)
    assert "super-secret-omega-token" not in rendered
    assert "super-secret-sonar-token" not in rendered
    assert status["omega"]["team_definition_present"] is True
    assert status["tirion"]["rules_present"] is True
    assert status["sonarqube"]["properties_present"] is True


def test_omega_bridge_skips_honestly_when_unconfigured():
    bridge = OmegaNightShiftBridge(server_url="", bearer_token="")
    result = bridge.dispatch_cycle("verify payment-service")
    assert result["dispatched"] is False
    assert result["status"] == "skipped_unconfigured"


def test_tirion_worker_reports_missing_cli():
    with patch("backend.nightshift.tirion_worker._find_tirion_bin", return_value=None):
        result = run_tirion_prompt("check flaky tests")
    assert result["executed"] is False
    assert result["status"] == "skipped_cli_missing"


def test_pull_the_plug_resumes_from_checkpoint_without_repeating_audit(tmp_path: Path):
    log_path = tmp_path / "runs" / "run_log.jsonl"
    report_path = tmp_path / "reports" / "MORNING_REPORT.md"
    checkpoint_path = tmp_path / "runs" / "checkpoint.json"
    checkpoint_path.parent.mkdir(parents=True, exist_ok=True)

    # Simulate a crash right after telemetry_audit and policy_check completed.
    checkpoint_path.write_text(
        json.dumps(
            {
                "cycle_id": "NS-crash12345",
                "started_at": "2026-12-20T00:00:00+00:00",
                "service": "payment-service",
                "completed_steps": ["telemetry_audit", "policy_check"],
                "cycle_complete": False,
                "audit": {
                    "service": "payment-service",
                    "status": "ok",
                    "policy_rules_loaded": 4,
                    "blocked_actions": 0,
                    "summary": "Pre-crash audit saved.",
                },
                "omega": {},
                "tirion": {"executed": False, "status": "skipped_disabled"},
                "integrations": {},
            }
        ),
        encoding="utf-8",
    )

    audit_calls = 0

    def counting_health_check(service: str):
        nonlocal audit_calls
        audit_calls += 1
        return {"service": service, "status": "ok", "policy_rules_loaded": 4, "blocked_actions": 0, "summary": "fresh"}

    entry = run_single_cycle(
        service="payment-service",
        log_path=log_path,
        report_path=report_path,
        checkpoint_path=checkpoint_path,
        omega_bridge=OmegaNightShiftBridge(server_url="", bearer_token=""),
        health_check=counting_health_check,
        resume_checkpoint=True,
    )

    assert entry["cycle_id"] == "NS-crash12345"
    assert entry["resumed_from_checkpoint"] is True
    assert audit_calls == 0  # Completed step was NOT repeated after restart.
    assert entry["summary"] == "Pre-crash audit saved."
    assert log_path.exists()
    assert report_path.exists()
    assert "NS-crash12345" in report_path.read_text(encoding="utf-8")


def test_morning_report_summarizes_entries(tmp_path: Path):
    log_path = tmp_path / "run_log.jsonl"
    report_path = tmp_path / "MORNING_REPORT.md"
    entries = [
        {"cycle_id": "NS-1", "timestamp": "2026-12-20T00:00:00+00:00", "service": "api", "status": "ok", "blocked_actions": 1, "omega": {"dispatched": False, "status": "skipped_unconfigured"}, "summary": "All good"},
        {"cycle_id": "NS-2", "timestamp": "2026-12-20T00:30:00+00:00", "service": "api", "status": "degraded", "blocked_actions": 2, "omega": {"dispatched": True, "status": "completed"}, "summary": "High latency"},
    ]
    log_path.write_text("\n".join(json.dumps(e) for e in entries) + "\n", encoding="utf-8")

    summary = build_morning_report(entries)
    assert summary["total_cycles"] == 2
    assert summary["healthy_cycles"] == 1
    assert summary["degraded_cycles"] == 1
    assert summary["omega_dispatched"] == 1
    assert summary["blocked_actions"] == 3

    written = write_morning_report(log_path=log_path, report_path=report_path)
    assert report_path.exists()
    assert "CORTEX Cloud Autopilot — Night Shift Morning Report" in written["markdown"]


def test_sonar_client_parses_quality_gate_and_issues():
    class FakeResp:
        ok = True
        status_code = 200

        def __init__(self, payload):
            self._payload = payload

        def json(self):
            return self._payload

    responses = [
        FakeResp({"projectStatus": {"status": "OK"}}),
        FakeResp(
            {
                "total": 1,
                "issues": [
                    {
                        "severity": "MINOR",
                        "rule": "python:S1192",
                        "component": "GaneshNair007_CORTEX-CLOUD-AUTOPILOT:backend/api_server.py",
                        "line": 12,
                        "message": "Define a constant instead of duplicating this literal.",
                    }
                ],
            }
        ),
    ]
    with patch("backend.nightshift.sonarqube_client.requests.get", side_effect=responses):
        result = fetch_sonar_status(project_key="test-key", host_url="https://sonarcloud.io")
    assert result["quality_gate"] == "OK"
    assert result["open_issues"] == 1
    assert len(result["top_issues"]) == 1
    assert result["error"] is None


def test_runner_rejects_path_traversal(tmp_path: Path):
    base = tmp_path / "repo"
    base.mkdir()
    outside = tmp_path / "outside.jsonl"
    try:
        _resolve_repo_path(outside, allowed_base=base)
        raise AssertionError("Expected ValueError for path traversal")
    except ValueError:
        pass


def test_tirion_prompt_sanitizer_blocks_flag_injection():
    assert _sanitize_prompt("--dangerous-flag").startswith("Task: --dangerous-flag")
    assert "\x00" not in _sanitize_prompt("hello\x00world")


def test_otel_telemetry_writes_structured_span(tmp_path: Path):
    from backend.nightshift.telemetry import new_trace_id, trace_step

    traces_file = tmp_path / "traces.jsonl"
    tid = new_trace_id()
    with trace_step("nightshift.test_step", tid, attributes={"cortex.service": "api"}, traces_path=traces_file):
        pass
    lines = traces_file.read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 1
    span = json.loads(lines[0])
    assert span["trace_id"] == tid
    assert span["name"] == "nightshift.test_step"
    assert span["status"] == "OK"
    assert span["attributes"]["cortex.service"] == "api"


def test_mcp_server_lists_and_calls_tools():
    import importlib.util

    spec = importlib.util.spec_from_file_location(
        "cortex_mcp_server",
        Path(__file__).resolve().parents[2] / "nightshift" / "mcp" / "cortex_mcp_server.py",
    )
    mod = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(mod)

    listed = mod._handle_request({"id": 1, "method": "tools/list"})
    tool_names = [t["name"] for t in listed["result"]["tools"]]
    assert "get_nightshift_status" in tool_names
    assert "get_morning_report" in tool_names
    assert "get_sonarqube_status" in tool_names

    called = mod._handle_request({"id": 2, "method": "tools/call", "params": {"name": "get_nightshift_status"}})
    payload = json.loads(called["result"]["content"][0]["text"])
    assert "integrations" in payload


def test_remediation_loop_blocks_pr_when_tests_fail(tmp_path: Path):
    from backend.nightshift.remediation_loop import remediate_sonar_issue

    calls: list[list[str]] = []

    def fake_cmd(cmd: list[str], cwd: Path):
        calls.append(cmd)
        if cmd[:3] == ["git", "status", "--porcelain"]:
            return 0, " M backend/foo.py"
        if "pytest" in cmd:
            return 1, "1 failed"
        return 0, "ok"

    def fake_tirion(prompt: str, cwd: Path | None = None):
        return {"executed": True, "status": "ok"}

    issue = {"rule": "python:S1234", "component": "proj:backend/foo.py", "line": 10, "message": "Fix issue"}
    res = remediate_sonar_issue(issue, repo_root=tmp_path, tirion_runner=fake_tirion, cmd_runner=fake_cmd)
    assert res["status"] == "rejected_tests_failed"
    assert res["pr_opened"] is False
    assert not any(c[:3] == ["gh", "pr", "create"] for c in calls)


def test_remediation_loop_dry_run_builds_safe_branch(tmp_path: Path):
    from backend.nightshift.remediation_loop import remediate_sonar_issue

    issue = {"rule": "docker:S8541", "component": "proj:backend/Dockerfile", "line": 12, "message": "Pin wheel"}
    res = remediate_sonar_issue(issue, repo_root=tmp_path, dry_run=True)
    assert res["status"] == "dry_run_ready"
    assert res["branch"].startswith("nightshift/fix-docker-s8541-")
    assert res["pr_opened"] is False


def test_scan_secrets_clean_directory(tmp_path: Path):
    from backend.scripts.scan_secrets import main as scan_main, scan_paths

    (tmp_path / "app.py").write_text("SERVICE = 'payment-service'\nPORT = 8000\n", encoding="utf-8")
    (tmp_path / "config.ts").write_text("export const MODEL = 'ollama:llama3.1:latest';\n", encoding="utf-8")
    findings, count = scan_paths([tmp_path])
    assert findings == []
    assert count == 2
    assert scan_main([str(tmp_path)], workspace=tmp_path) == 0


def test_scan_secrets_detects_and_redacts_tokens(tmp_path: Path, capsys):
    from backend.scripts.scan_secrets import main as scan_main, scan_paths

    tok_aws = "AKIA" + "1234567890ABCDEF"
    tok_gh = "ghp_" + "AbCdEf1234567890GhIjKlMn"
    tok_sk = "sk-" + "XyZ9876543210AbCdEfGhIj"
    tok_sonar = "sqp_" + "0123456789abcdef0123456789"
    tok_pk = "-----BEGIN RSA " + "PRIVATE KEY-----"
    tok_generic = "A1b2C3d4E5f6G7h8I9j0K1l2"

    (tmp_path / "leaks.txt").write_text(
        "\n".join(
            [
                f"aws={tok_aws}",
                f"gh={tok_gh}",
                f"sk={tok_sk}",
                f"sq={tok_sonar}",
                tok_pk,
                f'api_secret = "{tok_generic}"',
            ]
        ),
        encoding="utf-8",
    )

    findings, count = scan_paths([tmp_path])
    assert count == 1
    assert len(findings) >= 6
    rc = scan_main([str(tmp_path)], workspace=tmp_path)
    assert rc == 1
    captured = capsys.readouterr()
    for raw_secret in (tok_aws, tok_gh, tok_sk, tok_sonar, tok_pk, tok_generic):
        assert raw_secret not in captured.err
    assert "***" in captured.err


def test_scan_secrets_skips_ignored_dirs_env_example_and_placeholders(tmp_path: Path):
    from backend.scripts.scan_secrets import main as scan_main, scan_paths

    tok_gh = "ghp_" + "AbCdEf1234567890GhIjKlMn"
    (tmp_path / ".env.example").write_text(f"TOKEN={tok_gh}\n", encoding="utf-8")
    (tmp_path / "package-lock.json").write_text(f'{{"tok":"{tok_gh}"}}\n', encoding="utf-8")
    for ignored in ("node_modules", ".venv", "runs", ".omega", "coverage", "dist"):
        sub = tmp_path / ignored
        sub.mkdir()
        (sub / "ignored.txt").write_text(f"TOKEN={tok_gh}\n", encoding="utf-8")
    (tmp_path / "binary.png").write_bytes(b"\x89PNG\r\n\x1a\n\x00" + tok_gh.encode("utf-8"))
    (tmp_path / "placeholders.py").write_text(
        'SONAR_TOKEN = "your-placeholder-token-value-123456"\n', encoding="utf-8"
    )

    findings, _ = scan_paths([tmp_path])
    assert findings == []
    assert scan_main([str(tmp_path)], workspace=tmp_path) == 0
    assert scan_main([str(tmp_path / "missing-path")], workspace=tmp_path) == 2


def test_scan_secrets_passes_on_repository():
    import subprocess
    import sys

    repo_root = Path(__file__).resolve().parents[2]
    proc = subprocess.run(
        [sys.executable, "-m", "backend.scripts.scan_secrets"],
        cwd=str(repo_root),
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stdout + "\n" + proc.stderr

def test_scanner_rejects_parent_path(tmp_path):
    from backend.scripts.scan_secrets import main
    assert main([".."], workspace=tmp_path) == 2


def test_classify_issue_risk_tiers():
    from backend.nightshift.issue_memory import classify_issue_risk

    assert classify_issue_risk({"component": "app:backend/cortex/policies.py", "rule": "S100"})["risk"] == "CRITICAL"
    assert classify_issue_risk({"component": "app:.env.local", "rule": "S101"})["risk"] == "CRITICAL"
    assert classify_issue_risk({"component": "app:.github/workflows/ci.yml", "rule": "S200"})["risk"] == "HIGH"
    assert classify_issue_risk({"component": "app:backend/auth.py", "rule": "S201"})["risk"] == "HIGH"
    assert classify_issue_risk({"component": "app:frontend/README.md", "rule": "docs:lint", "message": "dead script"})["risk"] == "LOW"
    assert classify_issue_risk({"component": "app:src/adapters/sonar.ts", "rule": "typescript:S8786"})["risk"] == "MEDIUM"


def test_issue_memory_ledger_persists_and_deduplicates(tmp_path):
    from backend.nightshift.issue_memory import IssueMemoryLedger, IssueStatus

    ledger_path = tmp_path / "issue_ledger.json"
    issue = {"rule": "docs:missing-script", "component": "frontend/README.md", "line": 54, "message": "lint:console missing"}

    ledger = IssueMemoryLedger(ledger_path)
    first = ledger.register(issue)
    second = ledger.register(issue)
    assert first.id == second.id
    assert ledger.should_process(first.id) is True

    ledger.transition(first.id, IssueStatus.VERIFIED, attempts=1, branch="nightshift/fix-docs")
    reloaded = IssueMemoryLedger(ledger_path)
    assert reloaded.should_process(first.id) is False
    assert reloaded.summary()["verified"] == 1
    assert reloaded.summary()["total_unique"] == 1


def test_remediation_loop_blocks_critical_and_defers_high(tmp_path):
    from backend.nightshift.issue_memory import IssueMemoryLedger
    from backend.nightshift.remediation_loop import remediate_sonar_issue

    ledger = IssueMemoryLedger(tmp_path / "ledger.json")
    calls = []

    def never_run(cmd, cwd):
        calls.append(cmd)
        return 0, ""

    crit = remediate_sonar_issue(
        {"rule": "S999", "component": "backend/cortex/policies.py", "message": "policy change"},
        repo_root=tmp_path,
        cmd_runner=never_run,
        ledger=ledger,
    )
    high = remediate_sonar_issue(
        {"rule": "S888", "component": ".github/workflows/deploy.yml", "message": "ci change"},
        repo_root=tmp_path,
        cmd_runner=never_run,
        ledger=ledger,
    )
    assert crit["status"] == "blocked_critical_risk"
    assert high["status"] == "deferred_needs_approval"
    assert calls == []
    assert ledger.summary()["blocked"] == 1
    assert ledger.summary()["deferred"] == 1


def test_remediation_loop_self_heals_on_second_attempt(tmp_path, monkeypatch):
    from backend.nightshift.issue_memory import IssueMemoryLedger
    from backend.nightshift.remediation_loop import remediate_sonar_issue

    monkeypatch.setattr("backend.nightshift.remediation_loop.shutil.which", lambda name: None)
    ledger = IssueMemoryLedger(tmp_path / "ledger.json")
    prompts = []
    pytest_attempts = {"n": 0}

    def fake_tirion(prompt, cwd=None):
        prompts.append(prompt)
        return {"executed": True, "status": "ok"}

    def fake_cmd(cmd, cwd):
        if cmd[:3] == ["git", "status", "--porcelain"]:
            return 0, " M src/adapters/sonar.ts"
        if "pytest" in cmd:
            pytest_attempts["n"] += 1
            if pytest_attempts["n"] == 1:
                return 1, "AssertionError: expected True got False"
            return 0, "1 passed"
        return 0, "ok"

    res = remediate_sonar_issue(
        {"rule": "typescript:S8786", "component": "src/adapters/sonar.ts", "line": 24, "message": "Simplify regex"},
        repo_root=tmp_path,
        tirion_runner=fake_tirion,
        cmd_runner=fake_cmd,
        ledger=ledger,
        max_attempts=2,
    )
    assert res["attempts"] == 2
    assert "AssertionError: expected True got False" in prompts[1]
    assert ledger.summary()["tests_passed"] == 1

