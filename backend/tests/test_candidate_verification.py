"""Sonar API evidence fixtures. No network calls."""
from backend.nightshift.candidate_verification import verify_candidate

SHA = "a" * 40


class Response:
    def __init__(self, result):
        self.result = result
    def raise_for_status(self):
        return None
    def json(self):
        return self.result


def request_of(*, analysed=SHA, gate="OK", task="SUCCESS"):
    def request(url, **kwargs):
        if url.endswith("/api/ce/task"):
            return Response({"task": {"status": task, "componentKey": "org_repo", "analysisId": "AN-1"}})
        if url.endswith("/api/project_analyses/search"):
            return Response({"analyses": [{"key": "AN-1", "revision": analysed}]})
        if url.endswith("/api/qualitygates/project_status"):
            return Response({"projectStatus": {"status": gate}})
        raise AssertionError(url)
    return request


def test_exact_revision_verified():
    r = verify_candidate("org_repo", SHA, ce_task_id="CE-1", request=request_of())
    assert r["status"] == "verified"
    assert r["analysis_id"] == "AN-1"


def test_stale_main_gate_cannot_verify_candidate():
    r = verify_candidate("org_repo", SHA, ce_task_id="CE-1", request=request_of(analysed="b" * 40))
    assert r["status"] == "unverified" and r["reason"] == "analysis_revision_mismatch"


def test_failed_gate_is_unverified():
    r = verify_candidate("org_repo", SHA, ce_task_id="CE-1", request=request_of(gate="ERROR"))
    assert r["status"] == "unverified" and r["gate"] == "ERROR"


def test_processing_task_is_not_passed():
    r = verify_candidate("org_repo", SHA, ce_task_id="CE-1", request=request_of(task="PENDING"))
    assert r["status"] == "unverified"
