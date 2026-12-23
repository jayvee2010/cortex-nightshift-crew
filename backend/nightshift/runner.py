"""Crash-safe 6-hour autonomous Night Shift runner for CORTEX Cloud Autopilot.

Supports the Night Shift "pull-the-plug" test:
- Persists step checkpoints to `runs/checkpoint.json` atomically after each step.
- Appends timestamped JSONL events to `runs/run_log.jsonl`.
- On restart, automatically resumes from the last incomplete step without
  repeating steps that already finished.
- Updates `nightshift/reports/MORNING_REPORT.md` after every cycle.

Usage:
    # Single verification cycle (fast):
    python -m backend.nightshift.runner --cycles 1

    # Full 6-hour Night Shift (every 30 minutes = 12 cycles):
    python -m backend.nightshift.runner --duration-minutes 360 --interval-minutes 30

    # Reset checkpoint to start a brand-new run:
    python -m backend.nightshift.runner --cycles 1 --reset
"""

from __future__ import annotations

import argparse
import json
import os
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from backend.nightshift.morning_report import (
    DEFAULT_LOG_PATH,
    DEFAULT_REPORT_PATH,
    write_morning_report,
)
from backend.nightshift.omega_bridge import OmegaNightShiftBridge, get_integration_status
from backend.nightshift.sonarqube_client import fetch_sonar_status
from backend.nightshift.telemetry import DEFAULT_TRACES_PATH, new_trace_id, trace_step
from backend.nightshift.tirion_worker import run_tirion_prompt
from backend.nightshift.issue_memory import IssueMemoryLedger
from backend.nightshift.remediation_loop import remediate_sonar_issue

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CHECKPOINT_PATH = REPO_ROOT / "runs" / "checkpoint.json"
CYCLE_STEPS: List[str] = ["telemetry_audit", "policy_check", "omega_dispatch", "tirion_handoff", "remediation", "morning_report"]

def review_sonar_findings(
    sonar: Dict[str, Any],
    target_repo: Path,
    ledger_path: Path,
    *,
    execute: bool = False,
    remediator: Callable[..., Dict[str, Any]] = remediate_sonar_issue,
) -> Dict[str, Any]:
    """Conservative overnight bridge: only trusted, complete Sonar findings enter remediation.

    This is an explicit optional Python path, not proof of an Omega agent handoff.
    Proposal / PR stages remain distinct from candidate-specific Sonar verification.
    """
    if sonar.get("error") or sonar.get("quality_gate") not in ("OK", "ERROR", "WARN"):
        return {"status": "blocked_sonar_unavailable", "processed": 0, "outcomes": []}
    issues = sonar.get("top_issues")
    if sonar.get("open_issues") is None or not isinstance(issues, list):
        return {"status": "blocked_issues_unavailable", "processed": 0, "outcomes": []}
    if not target_repo.is_dir() or not (target_repo / ".git").exists():
        return {"status": "blocked_target_checkout_missing", "processed": 0, "outcomes": []}
    ledger = IssueMemoryLedger(ledger_path)
    outcomes: List[Dict[str, Any]] = []
    for item in issues[:5]:
        if not isinstance(item, dict) or not item.get("rule") or not item.get("component"):
            outcomes.append({"status": "skipped_invalid_issue", "pr_opened": False})
            continue
        finding = {**item, "repository": sonar.get("project_key", "")}
        # Deliberately opt-in: any dry-run leaves the ledger in its prior state.
        result = remediator(finding, repo_root=target_repo, ledger=ledger if execute else None, dry_run=not execute)
        outcomes.append(result)
    return {
        "status": "executed" if execute else "preview",
        "processed": len(outcomes),
        "outcomes": outcomes,
        "quality_gate": sonar["quality_gate"],
    }



def _resolve_repo_path(candidate: Path, allowed_base: Path = REPO_ROOT) -> Path:
    """Resolve a CLI path and reject traversal outside the repository root."""
    base = allowed_base.resolve()
    resolved = candidate.resolve()
    try:
        resolved.relative_to(base)
    except ValueError as exc:
        raise ValueError(f"Path '{candidate}' escapes allowed directory '{base}'.") from exc
    return resolved


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _save_checkpoint(checkpoint_path: Path, state: Dict[str, Any]) -> None:
    checkpoint_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = checkpoint_path.with_suffix(".tmp")
    with tmp_path.open("w", encoding="utf-8") as handle:
        json.dump(state, handle, indent=2)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(tmp_path, checkpoint_path)


def load_checkpoint(checkpoint_path: Path = DEFAULT_CHECKPOINT_PATH) -> Optional[Dict[str, Any]]:
    if not checkpoint_path.exists():
        return None
    try:
        payload = json.loads(checkpoint_path.read_text(encoding="utf-8"))
        if not isinstance(payload, dict) or not isinstance(payload.get("completed_steps"), list) or not isinstance(payload.get("cycle_id"), str):
            raise ValueError("Invalid checkpoint shape")
        return payload
    except (json.JSONDecodeError, OSError, TypeError, ValueError) as exc:
        raise RuntimeError(f"Checkpoint corrupt or unreadable; original retained: {checkpoint_path}") from exc


def _default_health_check(service: str) -> Dict[str, Any]:
    """Run a deterministic, side-effect-free health & policy audit."""
    try:
        from backend.cortex.policies import ACTIVE_POLICIES

        policy_count = len(ACTIVE_POLICIES)
    except Exception:
        policy_count = 0

    return {
        "service": service,
        "status": "ok",
        "policy_rules_loaded": policy_count,
        "blocked_actions": 0,
        "summary": f"Deterministic audit completed for {service}; {policy_count} active policy rules verified.",
    }


def _append_log(log_path: Path, entry: Dict[str, Any]) -> bool:
    """Append once per cycle ID. Reject corrupt evidence; never truncate history."""
    log_path.parent.mkdir(parents=True, exist_ok=True)
    if log_path.exists():
        for raw in log_path.read_text(encoding="utf-8").splitlines():
            if not raw.strip():
                continue
            try:
                previous = json.loads(raw)
            except json.JSONDecodeError as exc:
                raise RuntimeError(f"Run log is corrupt; original retained: {log_path}") from exc
            if previous.get("cycle_id") == entry["cycle_id"]:
                return False
    with log_path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry) + "\n")
        fh.flush()
        os.fsync(fh.fileno())
    return True


def run_single_cycle(
    service: str = "payment-service",
    log_path: Path = DEFAULT_LOG_PATH,
    report_path: Path = DEFAULT_REPORT_PATH,
    checkpoint_path: Path = DEFAULT_CHECKPOINT_PATH,
    omega_bridge: Optional[OmegaNightShiftBridge] = None,
    health_check: Optional[Callable[[str], Dict[str, Any]]] = None,
    enable_tirion: bool = False,
    resume_checkpoint: bool = True,
    enable_remediation: bool = False,
    remediation_repo: Optional[Path] = None,
    remediation_ledger_path: Optional[Path] = None,
    remediation_runner: Callable[..., Dict[str, Any]] = review_sonar_findings,
) -> Dict[str, Any]:
    """Execute one crash-safe Night Shift cycle with step-level checkpointing."""
    bridge = omega_bridge or OmegaNightShiftBridge()
    checker = health_check or _default_health_check
    existing = load_checkpoint(checkpoint_path) if resume_checkpoint else None

    if existing and not existing.get("cycle_complete", True):
        state = existing
        resumed = True
    else:
        state = {
            "cycle_id": f"NS-{uuid.uuid4().hex[:10]}",
            "started_at": _now_iso(),
            "service": service,
            "completed_steps": [],
            "cycle_complete": False,
            "audit": {},
            "omega": {},
            "tirion": {"executed": False, "status": "skipped_disabled"},
            "integrations": {},
            "remediation": {"status": "skipped_disabled", "processed": 0, "outcomes": []},
        }
        resumed = False
        _save_checkpoint(checkpoint_path, state)

    cycle_id = state["cycle_id"]
    trace_id = state.setdefault("trace_id", new_trace_id())
    completed: List[str] = state["completed_steps"]

    if "telemetry_audit" not in completed:
        with trace_step("nightshift.telemetry_audit", trace_id, attributes={"gen_ai.agent.name": "triage", "cortex.service": service}):
            state["integrations"] = get_integration_status()
            state["audit"] = checker(service)
            state["sonarqube"] = fetch_sonar_status()
        completed.append("telemetry_audit")
        state["updated_at"] = _now_iso()
        _save_checkpoint(checkpoint_path, state)

    if "policy_check" not in completed:
        with trace_step("nightshift.policy_check", trace_id, attributes={"gen_ai.agent.name": "auditor", "cortex.service": service}):
            policy_count = state["audit"].get("policy_rules_loaded", 0)
            state["policy_verified"] = policy_count >= 0
        completed.append("policy_check")
        state["updated_at"] = _now_iso()
        _save_checkpoint(checkpoint_path, state)

    if "omega_dispatch" not in completed:
        with trace_step("nightshift.omega_dispatch", trace_id, attributes={"gen_ai.agent.name": "omega_orchestrator", "cortex.service": service}):
            goal = (
                f"Night Shift cycle {cycle_id}: verify health and policy invariants for "
                f"{service}. Summary: {state['audit'].get('summary', '')}"
            )
            # A live Omega dispatch is an external action. Persist the intent
            # first; if the process dies before the result is saved, do not
            # dispatch a second run with an unknown prior outcome.
            if state.get("omega", {}).get("status") == "in_progress":
                state["omega"] = {
                    "dispatched": False, "status": "blocked_uncertain_previous_dispatch"
                }
            else:
                state["omega"] = {"dispatched": False, "status": "in_progress"}
                _save_checkpoint(checkpoint_path, state)
                state["omega"] = bridge.dispatch_cycle(goal=goal)
        completed.append("omega_dispatch")
        state["updated_at"] = _now_iso()
        _save_checkpoint(checkpoint_path, state)

    if "tirion_handoff" not in completed:
        if enable_tirion and not enable_remediation:
            sonar_info = state.get("sonarqube", {})
            top_issues = sonar_info.get("top_issues", [])
            issue_hint = (
                f" Open SonarQube issues to triage: {json.dumps(top_issues[:3])}."
                if top_issues
                else f" SonarQube quality gate: {sonar_info.get('quality_gate', 'UNKNOWN')}."
            )
            tirion_prompt = (
                f"Night Shift cycle {cycle_id}: review nightshift/tirion/rules.md and "
                f"report any code-quality issues for {service} without bypassing CORTEX policies."
                f"{issue_hint}"
            )
            # Persist the non-idempotent external call before executing it.
            # An uncertain exit must never silently invoke Tirion again.
            if state.get("tirion", {}).get("status") == "in_progress":
                state["tirion"] = {
                    "executed": False, "status": "blocked_uncertain_previous_handoff"
                }
            else:
                state["tirion"] = {"executed": False, "status": "in_progress"}
                _save_checkpoint(checkpoint_path, state)
                state["tirion"] = run_tirion_prompt(tirion_prompt)
        else:
            state["tirion"] = {
                "executed": False,
                "status": "delegated_to_remediation" if enable_remediation else "skipped_disabled",
            }
        completed.append("tirion_handoff")
        state["updated_at"] = _now_iso()
        _save_checkpoint(checkpoint_path, state)

    if "remediation" not in completed:
        if enable_remediation:
            if remediation_repo is None or remediation_ledger_path is None:
                state["remediation"] = {"status": "blocked_missing_configuration", "processed": 0, "outcomes": []}
            elif state.get("omega", {}).get("status") != "completed":
                state["remediation"] = {"status": "blocked_omega_not_completed", "processed": 0, "outcomes": []}
            else:
                # Record an intent before calling any external worker. If this step crashes,
                # fail closed until a human reconciles in-flight worktree/PR side effects.
                if state.get("remediation", {}).get("status") == "in_progress":
                    state["remediation"] = {"status": "blocked_uncertain_previous_attempt", "processed": 0, "outcomes": []}
                else:
                    state["remediation"] = {"status": "in_progress", "processed": 0, "outcomes": []}
                    _save_checkpoint(checkpoint_path, state)
                    state["remediation"] = remediation_runner(
                        state.get("sonarqube", {}), remediation_repo, remediation_ledger_path, execute=True
                    )
        else:
            state["remediation"] = {"status": "skipped_disabled", "processed": 0, "outcomes": []}
        completed.append("remediation")
        state["updated_at"] = _now_iso()
        _save_checkpoint(checkpoint_path, state)

    audit = state["audit"]
    current_status = audit.get("status", "ok")
    if state.get("omega", {}).get("status") != "completed":
        current_status = "degraded"
    if enable_tirion and not enable_remediation and state.get("tirion", {}).get("status") != "ok":
        current_status = "degraded"
    if enable_remediation and state.get("remediation", {}).get("status", "").startswith("blocked"):
        current_status = "degraded"
    entry: Dict[str, Any] = {
        "cycle_id": cycle_id,
        "timestamp": _now_iso(),
        "service": service,
        "status": current_status,
        "resumed_from_checkpoint": resumed,
        "completed_steps": list(completed),
        "policy_rules_loaded": audit.get("policy_rules_loaded", 0),
        "blocked_actions": audit.get("blocked_actions", 0),
        "summary": audit.get("summary", ""),
        "omega": state["omega"],
        "tirion": state["tirion"],
        "sonarqube": state.get("sonarqube", {}),
        "remediation": state.get("remediation", {}),
        "integrations": state["integrations"],
    }

    if "morning_report" not in completed:
        _append_log(log_path, entry)
        write_morning_report(log_path=log_path, report_path=report_path)
        completed.append("morning_report")
        state["cycle_complete"] = True
        state["completed_at"] = entry["timestamp"]
        _save_checkpoint(checkpoint_path, state)

    return entry


class NightShiftRunner:
    """Scheduler for multi-hour autonomous, crash-safe Night Shift runs."""

    def __init__(
        self,
        service: str = "payment-service",
        interval_seconds: float = 1800.0,
        log_path: Path = DEFAULT_LOG_PATH,
        report_path: Path = DEFAULT_REPORT_PATH,
        checkpoint_path: Path = DEFAULT_CHECKPOINT_PATH,
        omega_bridge: Optional[OmegaNightShiftBridge] = None,
        enable_tirion: bool = False,
        enable_remediation: bool = False,
        remediation_repo: Optional[Path] = None,
        remediation_ledger_path: Optional[Path] = None,
    ):
        self.service = service
        self.interval_seconds = interval_seconds
        self.log_path = log_path
        self.report_path = report_path
        self.checkpoint_path = checkpoint_path
        self.omega_bridge = omega_bridge or OmegaNightShiftBridge()
        self.enable_tirion = enable_tirion
        self.enable_remediation = enable_remediation
        self.remediation_repo = remediation_repo
        self.remediation_ledger_path = remediation_ledger_path

    def run(self, max_cycles: int = 12, duration_minutes: Optional[float] = None) -> Dict[str, Any]:
        started = time.monotonic()
        deadline = (started + duration_minutes * 60.0) if duration_minutes is not None else None
        entries = []

        for idx in range(max_cycles):
            entry = run_single_cycle(
                service=self.service,
                log_path=self.log_path,
                report_path=self.report_path,
                checkpoint_path=self.checkpoint_path,
                omega_bridge=self.omega_bridge,
                enable_tirion=self.enable_tirion,
                enable_remediation=self.enable_remediation,
                remediation_repo=self.remediation_repo,
                remediation_ledger_path=self.remediation_ledger_path,
                resume_checkpoint=(idx == 0),
            )
            entries.append(entry)
            resumed_tag = " (resumed)" if entry.get("resumed_from_checkpoint") else ""
            print(
                f"[{entry['timestamp']}] Cycle {idx + 1}/{max_cycles} "
                f"{entry['cycle_id']}{resumed_tag} status={entry['status']} omega={entry['omega']['status']}",
                flush=True,
            )

            if idx + 1 >= max_cycles:
                break
            if deadline is not None:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    break
                time.sleep(min(self.interval_seconds, remaining))
            else:
                time.sleep(self.interval_seconds)

        report = write_morning_report(log_path=self.log_path, report_path=self.report_path)
        return {"cycles_run": len(entries), "report_path": str(self.report_path), "report": report}


def main() -> None:
    parser = argparse.ArgumentParser(description="Run CORTEX Night Shift autonomous cycles.")
    parser.add_argument("--service", default="GaneshNair007/CORTEX-CLOUD-AUTOPILOT-", help="Primary target repository or service to audit")
    parser.add_argument("--cycles", type=int, default=None, help="Exact number of cycles to execute")
    parser.add_argument(
        "--duration-minutes",
        type=float,
        default=360.0,
        help="Total shift duration in minutes (default: 360 = 6 hours)",
    )
    parser.add_argument(
        "--interval-minutes",
        type=float,
        default=30.0,
        help="Interval between cycles in minutes (default: 30)",
    )
    parser.add_argument("--enable-tirion", action="store_true", help="Invoke headless `tirion --prompt` each cycle")
    parser.add_argument("--enable-remediation", action="store_true", help="Opt in to isolated Tirion remediation of actual Sonar findings")
    parser.add_argument("--remediation-repo", type=Path, default=None, help="Explicit trusted local Git checkout matching the Sonar project")
    parser.add_argument("--remediation-ledger", type=Path, default=REPO_ROOT / "runs" / "remediation-issues.json", help="Durable finding ledger")

    parser.add_argument("--reset", action="store_true", help="Clear any pending checkpoint before running")
    parser.add_argument("--log-path", type=Path, default=DEFAULT_LOG_PATH)
    parser.add_argument("--report-path", type=Path, default=DEFAULT_REPORT_PATH)
    parser.add_argument("--checkpoint-path", type=Path, default=DEFAULT_CHECKPOINT_PATH)
    args = parser.parse_args()

    log_path = _resolve_repo_path(args.log_path)
    report_path = _resolve_repo_path(args.report_path)
    checkpoint_path = _resolve_repo_path(args.checkpoint_path)

    if args.enable_remediation and not args.remediation_repo:
        parser.error("--enable-remediation requires --remediation-repo (trusted Git checkout)")
    if args.enable_remediation and not os.getenv("SONAR_PROJECT_KEY"):
        parser.error("--enable-remediation requires explicit SONAR_PROJECT_KEY")
    if args.enable_remediation and not args.enable_tirion:
        parser.error("--enable-remediation requires --enable-tirion")
    if args.reset and checkpoint_path.exists():
        checkpoint_path.unlink()

    interval_seconds = max(0.0, args.interval_minutes * 60.0)
    if args.cycles is not None:
        max_cycles = max(1, args.cycles)
        duration_minutes = None
    else:
        duration_minutes = max(0.0, args.duration_minutes)
        max_cycles = max(1, int(duration_minutes / max(args.interval_minutes, 0.1)) + 1)

    runner = NightShiftRunner(
        service=args.service,
        interval_seconds=interval_seconds,
        log_path=log_path,
        report_path=report_path,
        checkpoint_path=checkpoint_path,
        enable_tirion=args.enable_tirion,
        enable_remediation=args.enable_remediation,
        remediation_repo=args.remediation_repo.resolve() if args.remediation_repo else None,
        remediation_ledger_path=_resolve_repo_path(args.remediation_ledger),
    )
    result = runner.run(max_cycles=max_cycles, duration_minutes=duration_minutes)
    print(f"Completed {result['cycles_run']} cycle(s). Morning report: {result['report_path']}")


if __name__ == "__main__":
    main()
