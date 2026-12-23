"""Fail-closed SonarQube verification for an exact scanned Git revision.

Use AFTER the scanner returns a Compute Engine task ID. A project-wide green
quality gate is never proof that a particular PR commit was analysed.
"""
from __future__ import annotations

import argparse
import json
import os
from typing import Any, Callable

import requests


def verify_candidate(
    project: str,
    revision: str,
    *,
    ce_task_id: str,
    host: str = "https://sonarcloud.io",
    token: str | None = None,
    branch: str | None = None,
    request: Callable[..., Any] = requests.get,
) -> dict[str, Any]:
    """Return verified only if CE task, analysis revision and gate ALL match.

    The branch-scoped project-analyses endpoint is used. Pull-request scans
    without a retrievable matching revision remain UNVERIFIED, not passed.
    """
    if not project or not ce_task_id or len(revision) != 40 or not all(ch in "0123456789abcdefABCDEF" for ch in revision):
        raise ValueError("Project, CE task ID and full 40-character commit SHA are required")
    credentials = token if token is not None else os.getenv("SONAR_TOKEN", "")
    headers = {"Authorization": f"Bearer {credentials}"} if credentials else {}
    base = host.rstrip("/")
    evidence: dict[str, Any] = {
        "status": "unverified",
        "project": project,
        "revision": revision,
        "ce_task_id": ce_task_id,
        "analysis_id": None,
        "gate": None,
        "reason": None,
    }

    def get(path: str, params: dict[str, str]) -> dict[str, Any]:
        try:
            response = request(base + path, params=params, headers=headers, timeout=15)
            response.raise_for_status()
            data = response.json()
            if not isinstance(data, dict):
                raise ValueError("Unexpected response shape")
            return data
        except (requests.RequestException, ValueError) as exc:
            raise RuntimeError(f"Sonar API unavailable for {path}: {type(exc).__name__}") from exc

    try:
        task = get("/api/ce/task", {"id": ce_task_id}).get("task") or {}
        if task.get("status") != "SUCCESS" or not task.get("analysisId"):
            evidence["reason"] = "compute_engine_not_successful"
            return evidence
        if task.get("componentKey") and task["componentKey"] != project:
            evidence["reason"] = "wrong_sonar_project"
            return evidence
        analysis_id = str(task["analysisId"])
        evidence["analysis_id"] = analysis_id

        # Project analysis listings expose the full Git revision. Do not accept
        # the newest analysis or a passing gate without a matching commit.
        found = False
        for page in range(1, 6):
            params = {"project": project, "p": str(page), "ps": "100"}
            if branch:
                params["branch"] = branch
            results = get("/api/project_analyses/search", params).get("analyses") or []
            if not isinstance(results, list):
                raise ValueError("Malformed analyses list")
            match = next((a for a in results if isinstance(a, dict) and a.get("key") == analysis_id), None)
            if match:
                if str(match.get("revision") or "").lower() != revision.lower():
                    evidence["reason"] = "analysis_revision_mismatch"
                    return evidence
                found = True
                break
            if len(results) < 100:
                break
        if not found:
            evidence["reason"] = "matching_analysis_not_found"
            return evidence
        status = (get("/api/qualitygates/project_status", {"analysisId": analysis_id})
                  .get("projectStatus") or {}).get("status")
        evidence["gate"] = status
        if status == "OK":
            evidence["status"] = "verified"
            evidence["reason"] = "exact_revision_and_gate_confirmed"
        else:
            evidence["reason"] = "quality_gate_not_passed"
        return evidence
    except (RuntimeError, ValueError) as exc:
        evidence["reason"] = f"verification_unavailable:{type(exc).__name__}"
        return evidence


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate exact candidate SonarQube revision after CI analysis.")
    parser.add_argument("--project", required=True)
    parser.add_argument("--revision", required=True)
    parser.add_argument("--ce-task-id", required=True)
    parser.add_argument("--branch")
    args = parser.parse_args()
    result = verify_candidate(args.project, args.revision, ce_task_id=args.ce_task_id, branch=args.branch)
    print(json.dumps(result, indent=2))
    return 0 if result["status"] == "verified" else 1


if __name__ == "__main__":
    raise SystemExit(main())
