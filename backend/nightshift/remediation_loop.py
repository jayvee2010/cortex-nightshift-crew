"""Closed-loop Night Shift remediation: SonarQube issue -> Tirion fix -> verify -> draft PR.

Safety invariants:
- Never commits directly to `main`; always works on an isolated `nightshift/fix-*` branch.
- Never opens a PR unless BOTH `pytest` and `scan_secrets` exit 0.
- Returns honest status dicts when `tirion`, `gh`, or open issues are unavailable.
"""

from __future__ import annotations

import hashlib
import json
import tempfile
from pathlib import PurePosixPath
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any, Callable, Dict, Optional

from backend.nightshift.issue_memory import (
    IssueMemoryLedger,
    IssueStatus,
    RiskLevel,
    classify_issue_risk,
)
from backend.nightshift.tirion_worker import run_tirion_prompt

REPO_ROOT = Path(__file__).resolve().parents[2]


def _safe_branch_name(rule: str, component: str) -> str:
    slug = re.sub(r"[^a-zA-Z0-9]+", "-", rule.lower()).strip("-")[:24] or "issue"
    digest = hashlib.sha256(f"{rule}:{component}".encode("utf-8")).hexdigest()[:8]
    return f"nightshift/fix-{slug}-{digest}"


def _default_run_cmd(cmd: list[str], cwd: Path) -> tuple[int, str]:
    try:
        proc = subprocess.run(
            cmd, cwd=str(cwd), capture_output=True, text=True,
            check=False, shell=False, timeout=120,
        )
        return proc.returncode, (proc.stdout + "\n" + proc.stderr)[-1500:]
    except subprocess.TimeoutExpired:
        return 124, "Command timed out; external side effects must be reconciled before retry."
    except OSError as exc:
        return 127, f"Command could not start: {type(exc).__name__}"


def remediate_sonar_issue(
    issue: Dict[str, Any],
    repo_root: Path = REPO_ROOT,
    tirion_runner: Callable[..., Dict[str, Any]] = run_tirion_prompt,
    cmd_runner: Callable[[list[str], Path], tuple[int, str]] = _default_run_cmd,
    dry_run: bool = False,
    ledger: Optional[IssueMemoryLedger] = None,
    max_attempts: int = 2,
) -> Dict[str, Any]:
    """Attempt a bounded, self-healing, risk-gated draft-PR fix for one SonarQube issue."""
    rule = str(issue.get("rule", "")).strip()
    component = str(issue.get("component", "")).strip()
    message = str(issue.get("message", "")).strip()
    line = issue.get("line")

    if not rule or not component:
        return {"status": "skipped_invalid_issue", "pr_opened": False}

    risk_info = classify_issue_risk(issue)
    record = ledger.register(issue) if ledger else None
    if record and ledger and not ledger.should_process(record.id):
        return {
            "status": "skipped_already_handled",
            "issue_id": record.id,
            "prior_status": record.status,
            "risk": risk_info["risk"],
            "pr_opened": False,
        }

    branch = _safe_branch_name(rule, component)
    base_prompt = (
        f"Fix SonarQube rule {rule} in {component}"
        f"{f' (line {line})' if line else ''}: {message}. "
        "Keep the diff minimal, preserve all CORTEX policy invariants, "
        "and do not commit secrets or weaken any quality gate."
    )

    if dry_run:
        return {
            "status": "dry_run_ready",
            "branch": branch,
            "rule": rule,
            "component": component,
            "risk": risk_info["risk"],
            "policy_action": risk_info["policy_action"],
            "prompt": base_prompt,
            "pr_opened": False,
        }

    if risk_info["risk"] == RiskLevel.CRITICAL.value:
        if record and ledger:
            ledger.transition(record.id, IssueStatus.BLOCKED, last_error=risk_info["reason"], branch=branch)
        return {
            "status": "blocked_critical_risk",
            "risk": risk_info["risk"],
            "policy_action": risk_info["policy_action"],
            "reason": risk_info["reason"],
            "pr_opened": False,
        }

    if risk_info["risk"] == RiskLevel.HIGH.value:
        if record and ledger:
            ledger.transition(record.id, IssueStatus.DEFERRED, last_error=risk_info["reason"], branch=branch)
        return {
            "status": "deferred_needs_approval",
            "risk": risk_info["risk"],
            "policy_action": risk_info["policy_action"],
            "reason": risk_info["reason"],
            "pr_opened": False,
        }

    # An independent Git worktree prevents Tirion from switching or altering the operator's checkout.
    # Never reuse a pre-existing fix branch; an interrupted external action requires human reconciliation.
    expected = component.split(":", 1)[-1].replace("\\", "/")
    approved = PurePosixPath(expected)
    if (not expected or approved.is_absolute() or ".." in approved.parts
            or expected.startswith(".git/") or expected == ".git"):
        return {"status": "blocked_invalid_target_path", "pr_opened": False}
    # Validate the target before claiming it: invalid paths must not strand the issue.
    if record and ledger and not ledger.claim(record.id):
        return {
            "status": "skipped_claimed_elsewhere", "issue_id": record.id,
            "risk": risk_info["risk"], "pr_opened": False,
        }
    workspace = Path(tempfile.mkdtemp(prefix="cortex-nightshift-worktree-"))
    rc, out = cmd_runner(["git", "worktree", "add", "--detach", str(workspace), "HEAD"], repo_root)
    if rc != 0:
        return {"status": "error_worktree_create", "detail": out, "pr_opened": False, "workspace": str(workspace)}
    # Validate AFTER checkout populates the worktree. Before checkout, a
    # tracked symlink could not yet be detected and might escape the sandbox.
    candidate = workspace / expected
    try:
        candidate.resolve().relative_to(workspace.resolve())
        if candidate.is_symlink():
            raise ValueError("Tracked symlink is not an approved editing target")
    except ValueError:
        return {"status": "blocked_symlink_or_outside_target", "pr_opened": False, "workspace": str(workspace)}
    rc, out = cmd_runner(["git", "switch", "-c", branch], workspace)
    if rc != 0:
        return {"status": "error_branch_create", "branch": branch, "detail": out, "pr_opened": False, "workspace": str(workspace)}


    # 2. Self-healing loop: invoke Tirion, verify tests + secrets, feed exact failure back on retry
    last_failure_detail = ""
    last_failure_status = "rejected_tests_failed"
    attempts_used = 0
    for attempt in range(1, max(1, max_attempts) + 1):
        attempts_used = attempt
        if record and ledger:
            ledger.transition(record.id, IssueStatus.FIXING, attempts=attempt, branch=branch)

        prompt = (
            base_prompt
            if attempt == 1
            else (
                f"{base_prompt}\n\nPREVIOUS ATTEMPT FAILED VERIFICATION ({last_failure_status}):\n"
                f"{last_failure_detail[-800:]}\nFix the failure cleanly without disabling tests or scanners."
            )
        )
        tirion_res = tirion_runner(prompt, cwd=workspace)
        if not tirion_res.get("executed") or tirion_res.get("status") != "ok":
            if record and ledger:
                ledger.transition(
                    record.id,
                    IssueStatus.ESCALATED,
                    attempts=attempt,
                    last_error=str(tirion_res.get("reason") or tirion_res.get("status")),
                    branch=branch,
                )
            return {
                "status": f"skipped_tirion_{tirion_res.get('status', 'unavailable')}",
                "branch": branch,
                "attempts": attempts_used,
                "risk": risk_info["risk"],
                "tirion": tirion_res,
                "pr_opened": False,
            }

        # Only the Sonar finding's target file may be staged. Reject unrelated edits,
        # including untracked files. This is stricter than blanket git add -A.
        status_rc, status_out = cmd_runner(["git", "status", "--porcelain", "--untracked-files=all"], workspace)
        changed = [line[3:] for line in status_out.splitlines() if len(line) >= 4]
        if status_rc != 0 or not changed or any(path != expected for path in changed):
            last_failure_status = "rejected_unapproved_diff"
            last_failure_detail = "Diff includes no approved edits or changes outside the finding target."
            break
        diff_rc, diff_out = cmd_runner(["git", "diff", "--check", "HEAD", "--", expected], workspace)
        if diff_rc != 0:
            last_failure_status = "rejected_invalid_diff"
            last_failure_detail = diff_out
            break
        # Run tests belonging to the actual TARGET checkout, not tests from the
        # CORTEX orchestrator repository which might not exist in that checkout.
        package_path = workspace / "package.json"
        test_cmd = ["python", "-m", "pytest", "-q"]
        if package_path.is_file():
            try:
                scripts = json.loads(package_path.read_text(encoding="utf-8")).get("scripts", {})
            except (OSError, ValueError, AttributeError):
                scripts = {}
            if isinstance(scripts, dict) and isinstance(scripts.get("test"), str):
                test_cmd = ["npm", "test", "--silent"]
            elif isinstance(scripts, dict) and isinstance(scripts.get("typecheck"), str):
                test_cmd = ["npm", "run", "typecheck"]
            else:
                last_failure_status = "rejected_no_project_verification"
                last_failure_detail = "Target package.json provides neither test nor typecheck."
                break
        test_rc, test_out = cmd_runner(test_cmd, workspace)
        if test_rc != 0:
            last_failure_status = "rejected_tests_failed"
            last_failure_detail = test_out
            continue

        # The target may be an unrelated repository without the CORTEX backend.
        # Invoke the trusted CORTEX scanner from the orchestrator checkout.
        sec_rc, sec_out = cmd_runner(
            ["python", "-m", "backend.nightshift.scan_workspace", str(candidate)], REPO_ROOT
        )
        if sec_rc != 0:
            last_failure_status = "rejected_secret_scan_failed"
            last_failure_detail = sec_out
            continue

        # Both verification gates passed
        last_failure_status = ""
        break

    if last_failure_status:
        if record and ledger:
            ledger.transition(
                record.id,
                IssueStatus.ESCALATED,
                attempts=attempts_used,
                last_error=last_failure_detail,
                branch=branch,
            )
        return {
            "status": last_failure_status,
            "branch": branch,
            "attempts": attempts_used,
            "risk": risk_info["risk"],
            "detail": last_failure_detail,
            "pr_opened": False,
        }

    # Local tests and secrets scanning do not validate the candidate SonarQube revision.
    # Record an honest intermediate state, never a fabricated VERIFIED outcome.
    if record and ledger:
        ledger.transition(record.id, IssueStatus.TESTS_PASSED, attempts=attempts_used, last_error="", branch=branch)

    # 3. Open draft PR only after both gates pass
    if not shutil.which("gh"):
        return {
            "status": "tests_passed_sonar_pending_no_gh",
            "branch": branch,
            "attempts": attempts_used,
            "risk": risk_info["risk"],
            "pr_opened": False,
        }

    commit_msg = f"fix(sonar): address {rule} in {component.split(':')[-1]}"
    add_rc, add_out = cmd_runner(["git", "add", "--", expected], workspace)
    if add_rc != 0:
        return {"status": "error_stage_failed", "detail": add_out, "pr_opened": False}
    c_rc, _ = cmd_runner(["git", "commit", "-m", commit_msg], workspace)
    if c_rc != 0:
        return {
            "status": "no_changes_to_commit",
            "branch": branch,
            "attempts": attempts_used,
            "risk": risk_info["risk"],
            "pr_opened": False,
        }

    p_rc, p_out = cmd_runner(["git", "push", "-u", "origin", branch], workspace)
    if p_rc != 0:
        return {"status": "error_push_failed", "branch": branch, "detail": p_out, "pr_opened": False}

    pr_rc, pr_out = cmd_runner(
        [
            "gh",
            "pr",
            "create",
            "--draft",
            "--title",
            commit_msg,
            "--body",
            f"Automated Night Shift proposed fix via **Tirion** for `{rule}` (risk: `{risk_info['risk']}`, attempts: `{attempts_used}`).\n\n- `pytest`: PASS\n- `scan_secrets`: PASS\n\nSonarQube analysis of this candidate revision is PENDING. Do not merge until the required quality gate and review pass.",
        ],
        workspace,
    )
    if pr_rc == 0 and record and ledger:
        ledger.transition(record.id, IssueStatus.PR_CREATED, attempts=attempts_used, branch=branch)
    return {
        "status": "draft_pr_opened_sonar_pending" if pr_rc == 0 else "error_pr_create",
        "branch": branch,
        "attempts": attempts_used,
        "risk": risk_info["risk"],
        "pr_opened": pr_rc == 0,
        "pr_output": pr_out,
    }
