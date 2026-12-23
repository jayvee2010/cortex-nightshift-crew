"""Native Tirion session verification. All CLI responses are test fixtures."""
import json
from types import SimpleNamespace
from unittest.mock import patch

from backend.nightshift.tirion_worker import run_tirion_prompt


def _invoke(output, code=0):
    with patch("backend.nightshift.tirion_worker._find_tirion_bin", return_value="tirion"), patch(
        "backend.nightshift.tirion_worker.subprocess.run",
        return_value=SimpleNamespace(returncode=code, stdout=output, stderr="sensitive"),
    ) as cli:
        result = run_tirion_prompt("Fix the safe docs issue")
    command = cli.call_args.args[0]
    assert "--format" in command and "result-json" in command
    return result


def test_session_with_native_tools_is_accepted():
    fixture = {"session_id": "sess_abc123", "exit_code": 0,
               "outcome": {"status": "completed"}, "tools": {"successes": 2}}
    result = _invoke(json.dumps(fixture))
    assert result["status"] == "ok"
    assert result["session_id"] == "sess_abc123"
    assert result["successful_tools"] == 2
    assert "stdout_tail" not in result


def test_plain_json_or_zero_tool_calls_are_not_accepted():
    assert _invoke('{"name":"write_file","args":{}}')["status"] == "unverified_session"
    fixture = {"session_id": "sess_abc123", "exit_code": 0,
               "outcome": {"status": "completed"}, "tools": {"successes": 0}}
    assert _invoke(json.dumps(fixture))["status"] == "unverified_session"


def test_failed_process_is_not_success():
    assert _invoke("failed", code=1)["status"] == "failed"

def test_worker_does_not_inherit_repo_tokens(monkeypatch):
    monkeypatch.setenv("SONAR_TOKEN", "sonar-restricted")
    monkeypatch.setenv("GITHUB_TOKEN", "github-restricted")
    monkeypatch.setenv("OMEGA_BEARER_TOKEN", "omega-restricted")
    monkeypatch.setenv("GROQ_API_KEY", "provider-credential")
    with patch("backend.nightshift.tirion_worker._find_tirion_bin", return_value="tirion"), patch(
        "backend.nightshift.tirion_worker.subprocess.run",
        return_value=SimpleNamespace(returncode=1, stdout="", stderr=""),
    ) as cli:
        run_tirion_prompt("Review safe docs")
    options = cli.call_args.kwargs
    assert "SONAR_TOKEN" not in options["env"]
    assert "GITHUB_TOKEN" not in options["env"]
    assert "OMEGA_BEARER_TOKEN" not in options["env"]
    assert options["env"]["GROQ_API_KEY"] == "provider-credential"
    assert not any(cli.call_args.args[0][i + 1] == "shell" for i, flag in enumerate(cli.call_args.args[0][:-1]) if flag == "--allow-tool")
