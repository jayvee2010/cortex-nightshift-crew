"""Morning Report generator for CORTEX Cloud Autopilot Night Shift runs."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

DEFAULT_LOG_PATH = Path(__file__).resolve().parents[2] / "runs" / "run_log.jsonl"
DEFAULT_REPORT_PATH = Path(__file__).resolve().parents[2] / "nightshift" / "reports" / "MORNING_REPORT.md"


def load_run_log(log_path: Path = DEFAULT_LOG_PATH) -> List[Dict[str, Any]]:
    if not log_path.exists():
        return []
    entries: List[Dict[str, Any]] = []
    for line in log_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            entries.append(json.loads(line))
        except json.JSONDecodeError as exc:
            raise ValueError(f"Corrupt morning report source log: {log_path}") from exc
    return entries


def build_morning_report(entries: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Summarize Night Shift run-log entries into structured metrics and markdown."""
    total_cycles = len(entries)
    healthy_cycles = sum(1 for e in entries if e.get("status") == "ok")
    degraded_cycles = sum(1 for e in entries if e.get("status") == "degraded")
    error_cycles = sum(1 for e in entries if e.get("status") == "error")
    omega_dispatched = sum(1 for e in entries if e.get("omega", {}).get("dispatched") is True)
    blocked_actions = sum(int(e.get("blocked_actions", 0)) for e in entries)
    remediation_outcomes = [
        outcome for entry in entries
        for outcome in entry.get("remediation", {}).get("outcomes", [])
        if isinstance(outcome, dict)
    ]
    remediation_attempted = sum(int(e.get("remediation", {}).get("processed", 0)) for e in entries)
    remediation_draft_prs = sum(1 for o in remediation_outcomes if o.get("pr_opened") is True)
    remediation_blocked = sum(1 for o in remediation_outcomes if str(o.get("status", "")).startswith(("blocked", "deferred", "rejected", "error")))
    # A successful draft proposal is NOT a Sonar-verified fix.
    sonar_verified_fixes = sum(1 for o in remediation_outcomes if o.get("status") == "verified_exact_sonar_revision")

    started_at = entries[0].get("timestamp") if entries else None
    ended_at = entries[-1].get("timestamp") if entries else None
    generated_at = datetime.now(timezone.utc).isoformat()

    latest_integrations = entries[-1].get("integrations", {}) if entries else {}

    lines = [
        "# CORTEX Cloud Autopilot — Night Shift Morning Report",
        "",
        f"**Generated:** `{generated_at}`",
        f"**Window:** `{started_at or 'N/A'}` → `{ended_at or 'N/A'}`",
        "",
        "## Shift Summary",
        "",
        "| Metric | Value |",
        "| --- | --- |",
        f"| Total cycles executed | {total_cycles} |",
        f"| Healthy cycles (`ok`) | {healthy_cycles} |",
        f"| Degraded cycles | {degraded_cycles} |",
        f"| Error cycles | {error_cycles} |",
        f"| Omega runs dispatched | {omega_dispatched} |",
        f"| Unsafe actions blocked by policy | {blocked_actions} |",
        f"| Remediation finding decisions | {remediation_attempted} |",
        f"| Draft PRs proposed (not merged) | {remediation_draft_prs} |",
        f"| Blocked/rejected remediation outcomes | {remediation_blocked} |",
        f"| Exact-revision SonarQube verified fixes | {sonar_verified_fixes} |",
        "",
        "## Integration Status (Latest Cycle)",
        "",
    ]

    if latest_integrations:
        omega = latest_integrations.get("omega", {})
        tirion = latest_integrations.get("tirion", {})
        sonar = latest_integrations.get("sonarqube", {})
        live_sonar = entries[-1].get("sonarqube", {})
        lines.extend([
            f"- **Omega:** mode=`{omega.get('mode', 'unknown')}`, team_def=`{omega.get('team_definition_present', False)}`, sdk=`{omega.get('sdk_installed', False)}`",
            f"- **Tirion:** cli=`{tirion.get('cli_available', False)}`, rules=`{tirion.get('rules_present', False)}`, script=`{tirion.get('script_present', False)}`",
            f"- **SonarQube:** gate=`{live_sonar.get('quality_gate', 'UNKNOWN')}`, open_issues=`{live_sonar.get('open_issues', 'N/A')}`, workflow=`{sonar.get('workflow_present', False)}`, token_set=`{sonar.get('token_configured', False)}`",
        ])
    else:
        lines.append("- No cycles recorded yet. Run `python -m backend.nightshift.runner --cycles 1` to generate a baseline log.")

    lines.extend(["", "## Remediation decisions", ""])
    if remediation_outcomes:
        for outcome in remediation_outcomes[:20]:
            lines.append(
                "- **" + str(outcome.get("status", "unknown")) + "**"
                + (": " + str(outcome.get("branch")) if outcome.get("branch") else "")
                + (" (draft PR created)" if outcome.get("pr_opened") else "")
            )
    else:
        lines.append("No remediation outcomes were recorded; disabled or no eligible findings.")
    lines.extend(["", "## Cycle Log", ""])
    if entries:
        lines.append("| # | Cycle ID | Timestamp | Service | Status | Omega | Summary |")
        lines.append("| --- | --- | --- | --- | --- | --- | --- |")
        for idx, entry in enumerate(entries[-30:], start=max(1, len(entries) - 29)):
            lines.append(
                f"| {idx} | `{entry.get('cycle_id', '-')}` | `{entry.get('timestamp', '-')}` "
                f"| `{entry.get('service', '-')}` | `{entry.get('status', '-')}` "
                f"| `{entry.get('omega', {}).get('status', '-')}` "
                f"| {str(entry.get('summary', '')).replace('|', '/')} |"
            )
    else:
        lines.append("_No Night Shift cycles executed yet._")

    lines.extend([
        "",
        "## Morning Action Items",
        "",
        "- Review any `degraded` or `error` cycles above before enabling higher autonomy.",
        "- Verify your live **SonarQube** quality gate on the linked project dashboard.",
        "- Run `python -m backend.scripts.scan_secrets` before pushing overnight code changes.",
        "",
    ])

    markdown = "\n".join(lines)
    return {
        "generated_at": generated_at,
        "window_start": started_at,
        "window_end": ended_at,
        "total_cycles": total_cycles,
        "healthy_cycles": healthy_cycles,
        "degraded_cycles": degraded_cycles,
        "error_cycles": error_cycles,
        "omega_dispatched": omega_dispatched,
        "blocked_actions": blocked_actions,
        "remediation_attempted": remediation_attempted,
        "remediation_draft_prs": remediation_draft_prs,
        "remediation_blocked": remediation_blocked,
        "sonar_verified_fixes": sonar_verified_fixes,
        "markdown": markdown,
    }


def write_morning_report(
    log_path: Path = DEFAULT_LOG_PATH,
    report_path: Path = DEFAULT_REPORT_PATH,
) -> Dict[str, Any]:
    entries = load_run_log(log_path)
    report = build_morning_report(entries)
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(report["markdown"], encoding="utf-8")
    return report
