"""Safety regression fixtures for isolated remediation worktrees."""
from pathlib import Path
from backend.nightshift.remediation_loop import remediate_sonar_issue

def test_tirion_isolated_from_checkout_and_unrelated_edits_block(tmp_path: Path):
    commands = []
    observed_cwd = []
    def fake_cmd(cmd, cwd):
        commands.append((cmd, cwd))
        if cmd[:3] == ["git", "status", "--porcelain"]:
            return 0, " M README.md\n M backend/unrelated.py"
        return 0, ""
    def fake_tirion(prompt, cwd=None):
        observed_cwd.append(cwd)
        return {"executed": True, "status": "ok"}
    result = remediate_sonar_issue(
        {"rule": "python:S100", "component": "proj:README.md", "message": "missing documentation"},
        repo_root=tmp_path, tirion_runner=fake_tirion, cmd_runner=fake_cmd)
    assert result["status"] == "rejected_unapproved_diff"
    assert observed_cwd and observed_cwd[0] != tmp_path
    assert not any(cmd[:2] == ["git", "checkout"] for cmd, _ in commands)
    assert not any(cmd[:2] == ["git", "add"] for cmd, _ in commands)

def test_no_sonar_verification_claim_for_local_tests(tmp_path: Path):
    commands = []
    def fake_cmd(cmd, cwd):
        commands.append(cmd)
        if cmd[:3] == ["git", "status", "--porcelain"]:
            return 0, " M README.md"
        return 0, "passed"
    def fake_tirion(prompt, cwd=None):
        return {"executed": True, "status": "ok"}
    from unittest.mock import patch
    with patch("backend.nightshift.remediation_loop.shutil.which", return_value=None):
        result = remediate_sonar_issue(
            {"rule": "docs:missing", "component": "proj:README.md", "message": "outdated command"},
            repo_root=tmp_path, tirion_runner=fake_tirion, cmd_runner=fake_cmd)
    assert result["status"] == "tests_passed_sonar_pending_no_gh"
    assert result["pr_opened"] is False
    assert not any(cmd[:2] == ["git", "add"] for cmd in commands)
