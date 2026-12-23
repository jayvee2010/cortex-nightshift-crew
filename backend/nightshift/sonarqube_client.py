"""Read-only SonarQube Cloud API client for CORTEX Night Shift agents.

Fetches the live quality gate status and open issues for the configured
project key so Omega agents and the Morning Report act on real SonarQube
results instead of static assumptions.
"""

from __future__ import annotations

import os
from typing import Any, Dict, List

import requests

DEFAULT_HOST = "https://sonarcloud.io"
DEFAULT_PROJECT_KEY = "GaneshNair007_CORTEX-CLOUD-AUTOPILOT"


def fetch_sonar_status(
    project_key: str | None = None,
    host_url: str | None = None,
    timeout: int = 10,
) -> Dict[str, Any]:
    """Query SonarQube Cloud quality gate and open issue counts safely."""
    host = (host_url or os.getenv("SONAR_HOST_URL") or DEFAULT_HOST).rstrip("/")
    key = (project_key or os.getenv("SONAR_PROJECT_KEY") or DEFAULT_PROJECT_KEY).strip()
    token = os.getenv("SONAR_TOKEN", "").strip()
    headers = {"Authorization": f"Bearer {token}"} if token else {}

    result: Dict[str, Any] = {
        "project_key": key,
        "host_url": host,
        "quality_gate": "UNKNOWN",
        "open_issues": None,
        "top_issues": [],
        "error": None,
    }

    try:
        gate_resp = requests.get(
            f"{host}/api/qualitygates/project_status",
            params={"projectKey": key},
            headers=headers,
            timeout=timeout,
        )
        if gate_resp.ok:
            data = gate_resp.json()
            result["quality_gate"] = data.get("projectStatus", {}).get("status", "UNKNOWN")
        else:
            result["error"] = f"quality_gate_http_{gate_resp.status_code}"

        issues_resp = requests.get(
            f"{host}/api/issues/search",
            params={"componentKeys": key, "resolved": "false", "ps": 5},
            headers=headers,
            timeout=timeout,
        )
        if issues_resp.ok:
            idata = issues_resp.json()
            result["open_issues"] = int(idata.get("total", 0))
            top: List[Dict[str, Any]] = []
            for issue in idata.get("issues", [])[:5]:
                top.append(
                    {
                        "key": issue.get("key", ""),
                        "project": key,
                        "severity": issue.get("severity", "INFO"),
                        "rule": issue.get("rule", ""),
                        "component": issue.get("component", ""),
                        "line": issue.get("line"),
                        "message": issue.get("message", ""),
                    }
                )
            result["top_issues"] = top
    except Exception as exc:
        result["error"] = str(exc)

    return result
