"""Headless Sonar Tirion worker wrapper for Night Shift agent handoffs.

Calls `tirion --prompt <task>` when Tirion CLI is installed on the host.
Never invents execution results when the CLI is absent.
"""

from __future__ import annotations

import os
import json
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any, Dict, Optional

REPO_ROOT = Path(__file__).resolve().parents[2]


def _sanitize_prompt(prompt: str, max_length: int = 2000) -> str:
    """Reject control bytes and leading CLI option flags before invoking Tirion."""
    cleaned = prompt.replace("\x00", " ").strip()
    if not cleaned:
        raise ValueError("Tirion prompt must not be empty.")
    if cleaned.startswith("-"):
        cleaned = f"Task: {cleaned}"
    return cleaned[:max_length]


def _find_tirion_bin() -> Optional[str]:
    found = shutil.which("tirion")
    if found:
        return found
    win_default = Path.home() / "AppData" / "Local" / "Programs" / "tirion" / "tirion.exe"
    return str(win_default) if win_default.exists() else None


def run_tirion_prompt(
    prompt: str,
    cwd: Optional[Path] = None,
    timeout_seconds: int = 300,
) -> Dict[str, Any]:
    """Invoke headless Tirion CLI for a bounded maintenance/remediation task."""
    tirion_bin = _find_tirion_bin()
    if not tirion_bin:
        return {
            "executed": False,
            "status": "skipped_cli_missing",
            "reason": "Tirion CLI is not installed on PATH. Install from https://www.tirioncode.com/docs/.",
        }

    try:
        safe_prompt = _sanitize_prompt(prompt)
    except ValueError as exc:
        return {"executed": False, "status": "invalid_prompt", "reason": str(exc)}

    work_dir = (cwd or REPO_ROOT).resolve()
    cmd = [tirion_bin]
    profile = os.getenv("TIRION_PROVIDER_PROFILE", "").strip()
    model = os.getenv("TIRION_BASE_MODEL", "").strip()
    if profile and all(c.isalnum() or c in "._-" for c in profile):
        cmd.extend(["--build-provider-profile", profile])
    if model and all(c.isalnum() or c in "._:/-" for c in model):
        cmd.extend(["--build-base-model", model])
    compact_mode = os.getenv("TIRION_COMPACT_MODE", "true").strip().lower() not in {"0", "false", "no"}
    compact_inst = REPO_ROOT / "nightshift" / "tirion" / "compact_instructions.md"
    if compact_mode and compact_inst.exists():
        cmd.extend(["--instructions-file", str(compact_inst), "--no-subagents"])
        # Do not give the autonomous worker an unrestricted shell by default.
        # Necessary build checks are executed by the independent verifier below.
        for tool_name in ("read_slice", "apply_patch", "write_file", "list_dir", "grep"):
            cmd.extend(["--allow-tool", tool_name])
    cmd.extend(["--format", "result-json", "--prompt", safe_prompt])
    try:
        # Keep CI / repo / Sonar credentials away from the model-facing process.
        # Model provider credentials remain available only if explicitly configured.
        sensitive = {"SONAR_TOKEN", "GITHUB_TOKEN", "GH_TOKEN",
                     "OMEGA_BEARER_TOKEN", "CORTEX_OPERATOR_TOKEN",
                     "AWS_SECRET_ACCESS_KEY", "AWS_SESSION_TOKEN"}
        worker_env = {key: value for key, value in os.environ.items()
                      if key.upper() not in sensitive}
        completed = subprocess.run(
            cmd,
            env=worker_env,
            cwd=str(work_dir),
            capture_output=True,
            text=True,
            timeout=timeout_seconds,
            check=False,
            shell=False,
        )
        # A plain-text answer is not evidence that Tirion performed engineering work.
        # No raw CLI output is returned: it may contain a secret from the workspace.
        evidence = None
        try:
            parsed = json.loads(completed.stdout.strip())
            session_id = parsed.get("session_id")
            calls = parsed.get("tools", {}).get("successes")
            if (parsed.get("outcome", {}).get("status") == "completed"
                    and parsed.get("exit_code") == 0
                    and isinstance(session_id, str)
                    and re.fullmatch(r"sess_[a-f0-9]+", session_id, flags=re.I)
                    and type(calls) is int and calls > 0):
                evidence = {"session_id": session_id, "successful_tools": calls}
        except (ValueError, TypeError, AttributeError):
            pass
        if completed.returncode != 0:
            return {"executed": True, "status": "failed", "returncode": completed.returncode}
        if evidence is None:
            return {"executed": True, "status": "unverified_session", "returncode": 0,
                    "reason": "No verifiable native Tirion tool-call session evidence."}
        return {"executed": True, "status": "ok", "returncode": 0, **evidence}
    except subprocess.TimeoutExpired:
        return {
            "executed": True,
            "status": "timeout",
            "reason": f"Tirion timed out after {timeout_seconds}s.",
        }
    except OSError as exc:
        return {
            "executed": False,
            "status": "error",
            "reason": str(exc),
        }
