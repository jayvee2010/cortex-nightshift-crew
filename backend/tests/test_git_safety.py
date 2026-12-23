"""Git command timeout and diff checks use a test-only command runner."""
import subprocess
from pathlib import Path
from unittest.mock import patch

from backend.nightshift.remediation_loop import _default_run_cmd, remediate_sonar_issue


def test_command_timeout_returns_failure(tmp_path: Path):
    with patch("backend.nightshift.remediation_loop.subprocess.run", side_effect=subprocess.TimeoutExpired(["git"], 120)):
        rc, detail = _default_run_cmd(["git", "status"], tmp_path)
    assert rc != 0
    assert "timed out" in detail


def test_invalid_git_diff_never_opens_pr(tmp_path: Path):
    commands = []
    def cmd_runner(cmd, cwd):
        commands.append(cmd)
        if cmd[:3] == ["git", "status", "--porcelain"]:
            return 0, " M README.md"
        if cmd[:3] == ["git", "diff", "--check"]:
            return 1, "whitespace error"
        return 0, ""
    def tirion_runner(prompt, cwd=None):
        return {"executed": True, "status": "ok"}
    result = remediate_sonar_issue(
        {"rule": "docs:bad", "component": "repo:README.md", "message": "stale command"},
        repo_root=tmp_path, tirion_runner=tirion_runner, cmd_runner=cmd_runner,
    )
    assert result["status"] == "rejected_invalid_diff"
    assert not any(cmd[:2] == ["git", "add"] for cmd in commands)
    assert not any(cmd[:3] == ["gh", "pr", "create"] for cmd in commands)

def test_invalid_path_does_not_claim_issue(tmp_path: Path):
    from backend.nightshift.issue_memory import IssueMemoryLedger
    ledger = IssueMemoryLedger(tmp_path / "issues.json")
    issue = {"rule": "docs:safe", "component": "proj:../outside.md", "message": "invalid"}
    result = remediate_sonar_issue(issue, repo_root=tmp_path, ledger=ledger)
    assert result["status"] == "blocked_invalid_target_path"
    assert ledger.summary()["fixing"] == 0


def test_target_python_tests_not_orchestrator_test_path(tmp_path: Path):
    commands = []
    def cmd(cmd, cwd):
        commands.append(cmd)
        if cmd[:3] == ["git", "status", "--porcelain"]:
            return 0, " M README.md"
        if cmd[:3] == ["git", "diff", "--check"]:
            return 0, ""
        if "pytest" in cmd:
            return 1, "target tests failed"
        return 0, ""
    def tirion(prompt, cwd=None):
        return {"executed": True, "status": "ok"}
    result = remediate_sonar_issue(
        {"rule": "docs:safe", "component": "repo:README.md", "message": "stale docs"},
        repo_root=tmp_path, cmd_runner=cmd, tirion_runner=tirion, max_attempts=1,
    )
    assert result["status"] == "rejected_tests_failed"
    assert ["python", "-m", "pytest", "-q"] in commands
    assert not any("backend/tests/test_nightshift.py" in arg for cmdline in commands for arg in cmdline)
