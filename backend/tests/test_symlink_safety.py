"""Tracked symlink defence: an approved path may not resolve outside the worktree."""
import os
from pathlib import Path
from backend.nightshift.remediation_loop import remediate_sonar_issue


def test_symlink_in_checkout_is_rejected_before_tirion(tmp_path: Path):
    external = tmp_path / "outside"
    external.mkdir()
    called = []
    def cmd(cmd, cwd):
        if cmd[:3] == ["git", "worktree", "add"]:
            workspace = Path(cmd[-2]) if cmd[-1] == "HEAD" else Path(cmd[-1])
            (workspace / "README.md").symlink_to(external, target_is_directory=True)
        return 0, ""
    def tirion(prompt, cwd=None):
        called.append(True)
        return {"status": "ok", "executed": True}
    result = remediate_sonar_issue(
        {"rule": "docs:S1", "component": "project:README.md", "message": "stale docs"},
        repo_root=tmp_path, cmd_runner=cmd, tirion_runner=tirion,
    )
    assert result["status"] == "blocked_symlink_or_outside_target"
    assert not called
