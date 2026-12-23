"""Persistent issue memory and risk-based autonomy classifier for Night Shift.

Ensures overnight runs do progressive, deduplicated work across cycles instead of
repeatedly re-auditing the same finding, and enforces risk-tiered autonomy:
- LOW: docs, dead script refs, unused imports -> auto-fix & verify
- MEDIUM: missing tests, minor code smells -> verify & draft PR
- HIGH: auth, dependencies, CI/workflows, Docker -> require human approval
- CRITICAL: secrets, .env, payment/policy logic -> block & alert
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Any, Dict, List, Optional


class RiskLevel(str, Enum):
    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"
    CRITICAL = "CRITICAL"


class IssueStatus(str, Enum):
    DISCOVERED = "discovered"
    TRIAGED = "triaged"
    FIXING = "fixing"
    VERIFIED = "verified"
    TESTS_PASSED = "tests_passed"
    PR_CREATED = "pr_created"
    BLOCKED = "blocked"
    DEFERRED = "deferred"
    ESCALATED = "escalated"


_CRITICAL_KEYWORDS = (".env", "secret", "credential", "private_key", "payment", "billing", "policies.py")
_HIGH_PREFIXES = (".github/", "backend/security/", "backend/cortex/")
_HIGH_KEYWORDS = ("auth", "dockerfile", "package-lock.json", "requirements", "sonar-project.properties", "render.yaml")
_LOW_EXTENSIONS = (".md", ".rst", ".txt")
_LOW_KEYWORDS = ("unused", "lint:console", "documentation", "readme", "formatting", "dead script")


def issue_fingerprint(issue: Dict[str, Any]) -> str:
    """Return a stable deterministic ID for a discovered issue."""
    rule = str(issue.get("rule", "")).strip().lower()
    component = str(issue.get("component", "")).strip().replace("\\", "/").lower()
    project = str(issue.get("repository") or issue.get("project") or component.partition(":")[0]).strip().lower()
    sonar_key = str(issue.get("key") or issue.get("sonar_key") or "").strip()
    # Native SonarQube identifiers survive changes in message text and line location.
    message = re.sub(r"\s+", " ", str(issue.get("message") or "").strip().lower())
    source = str(issue.get("source_fingerprint") or "").strip()
    identity = ["sonar", project, sonar_key] if sonar_key else ["finding", project, rule, component, message, source]
    digest = hashlib.sha256(json.dumps(identity, ensure_ascii=False).encode("utf-8")).hexdigest()[:12]
    return f"NSI-{digest}"


def classify_issue_risk(issue: Dict[str, Any]) -> Dict[str, Any]:
    """Classify an issue into LOW/MEDIUM/HIGH/CRITICAL with deterministic policy action."""
    component = str(issue.get("component", "")).replace("\\", "/").lower()
    rel = component.split(":")[-1]
    rule = str(issue.get("rule", "")).lower()
    message = str(issue.get("message", "")).lower()
    haystack = f"{rel} {rule} {message}"

    if any(k in haystack for k in _CRITICAL_KEYWORDS):
        return {
            "risk": RiskLevel.CRITICAL.value,
            "policy_action": "block_and_alert",
            "auto_fix_allowed": False,
            "reason": "Touches secrets, credentials, payment, or core policy invariants.",
        }

    if any(rel.startswith(p) for p in _HIGH_PREFIXES) or any(k in haystack for k in _HIGH_KEYWORDS):
        return {
            "risk": RiskLevel.HIGH.value,
            "policy_action": "require_approval",
            "auto_fix_allowed": False,
            "reason": "Touches auth, CI workflows, Docker, dependencies, or quality-gate config.",
        }

    if rel.endswith(_LOW_EXTENSIONS) or any(k in haystack for k in _LOW_KEYWORDS):
        return {
            "risk": RiskLevel.LOW.value,
            "policy_action": "auto_fix_and_verify",
            "auto_fix_allowed": True,
            "reason": "Documentation, unused-code, or low-blast-radius maintenance item.",
        }

    return {
        "risk": RiskLevel.MEDIUM.value,
        "policy_action": "draft_pr",
        "auto_fix_allowed": True,
        "reason": "Code quality, test, or non-critical bug eligible for verified draft PR.",
    }


@dataclass
class IssueRecord:
    id: str
    rule: str
    component: str
    message: str
    risk: str
    policy_action: str
    status: str = IssueStatus.DISCOVERED.value
    attempts: int = 0
    line: Optional[int] = None
    last_error: str = ""
    branch: str = ""
    updated_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    history: List[Dict[str, Any]] = field(default_factory=list)


class IssueMemoryLedger:
    """Atomic JSON store tracking unique issue lifecycles across Night Shift cycles."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.records: Dict[str, IssueRecord] = {}
        self.load()

    @contextmanager
    def _exclusive(self):
        """Exclusive write lock. Stale locks must be reconciled, never silently bypassed."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        lock = self.path.with_name(self.path.name + ".lock")
        try:
            fd = os.open(lock, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError as exc:
            raise RuntimeError(f"Issue ledger locked; reconcile stale lock before retry: {lock}") from exc
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(str(os.getpid()))
                handle.flush()
                os.fsync(handle.fileno())
            yield
        finally:
            lock.unlink(missing_ok=True)

    def load(self) -> None:
        if not self.path.exists():
            self.records = {}
            return
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(raw, dict) or not isinstance(raw.get("issues"), dict):
                raise ValueError("Missing issues object")
            records = {}
            for key, value in raw["issues"].items():
                if not isinstance(value, dict) or value.get("id") != key:
                    raise ValueError("Invalid issue record")
                records[key] = IssueRecord(**value)
        except (OSError, json.JSONDecodeError, TypeError, ValueError) as exc:
            raise ValueError(f"Issue ledger is corrupt; original preserved: {self.path}") from exc
        self.records = records

    def _save_unlocked(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_name(self.path.name + f".{os.getpid()}.tmp")
        payload = {
            "updated_at": datetime.now(timezone.utc).isoformat(),
            "summary": self.summary(),
            "issues": {k: asdict(v) for k, v in self.records.items()},
        }
        try:
            with tmp.open("w", encoding="utf-8") as handle:
                json.dump(payload, handle, indent=2)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(tmp, self.path)
        finally:
            tmp.unlink(missing_ok=True)

    def save(self) -> None:
        with self._exclusive():
            self._save_unlocked()

    def register(self, issue: Dict[str, Any]) -> IssueRecord:
        fp = issue_fingerprint(issue)
        with self._exclusive():
            self.load()
            if fp in self.records:
                return self.records[fp]
            # Keep pre-upgrade IDs: old ledgers used rule/component/line.
            # Match a legacy record by stable semantic fields without rewriting its key.
            rule = str(issue.get("rule") or "").strip().lower()
            component = str(issue.get("component") or "").strip().replace("\\", "/").lower()
            message = re.sub(r"\s+", " ", str(issue.get("message") or "").strip().lower())
            for historical in self.records.values():
                # Only *old-format* issue IDs qualify for legacy migration.
                # A newer source-sensitive finding must reopen after its
                # source fingerprint changes.
                legacy_component = historical.component.strip().replace("\\", "/").lower()
                legacy_rule = historical.rule.strip().lower()
                legacy_line = str(historical.line or "")
                legacy_id = "NSI-" + hashlib.sha256(
                    f"{legacy_rule}:{legacy_component}:{legacy_line}".encode("utf-8")
                ).hexdigest()[:12]
                if historical.id != legacy_id:
                    continue
                if (historical.rule.strip().lower() == rule
                        and historical.component.strip().replace("\\", "/").lower() == component
                        and re.sub(r"\s+", " ", historical.message.strip().lower()) == message):
                    return historical
            risk_info = classify_issue_risk(issue)
            rec = IssueRecord(
                id=fp,
                rule=str(issue.get("rule", "")).strip(),
                component=str(issue.get("component", "")).strip(),
                message=str(issue.get("message", "")).strip(),
                line=issue.get("line") if isinstance(issue.get("line"), int) else None,
                risk=risk_info["risk"],
                policy_action=risk_info["policy_action"],
                status=IssueStatus.TRIAGED.value,
            )
            rec.history.append({"at": rec.updated_at, "from": None, "to": rec.status})
            self.records[fp] = rec
            self._save_unlocked()
            return rec

    def should_process(self, issue_id: str) -> bool:
        rec = self.records.get(issue_id)
        if not rec:
            return True
        return rec.status not in {
            IssueStatus.VERIFIED.value,
            IssueStatus.TESTS_PASSED.value,
            IssueStatus.PR_CREATED.value,
            IssueStatus.FIXING.value,
            IssueStatus.ESCALATED.value,
            IssueStatus.BLOCKED.value,
            IssueStatus.DEFERRED.value,
        }

    def claim(self, issue_id: str) -> bool:
        """Atomically claim a triaged issue before any worktree or external side effect.

        An interrupted claim remains FIXING and must be reconciled manually.
        """
        with self._exclusive():
            self.load()
            rec = self.records.get(issue_id)
            if rec is None or rec.status not in {
                IssueStatus.TRIAGED.value, IssueStatus.DISCOVERED.value
            }:
                return False
            rec.status = IssueStatus.FIXING.value
            rec.updated_at = datetime.now(timezone.utc).isoformat()
            rec.history.append({"at": rec.updated_at, "from": IssueStatus.TRIAGED.value, "to": rec.status})
            self._save_unlocked()
            return True

    def transition(
        self,
        issue_id: str,
        status: IssueStatus,
        *,
        attempts: Optional[int] = None,
        last_error: Optional[str] = None,
        branch: Optional[str] = None,
    ) -> IssueRecord:
        with self._exclusive():
            self.load()
            rec = self.records[issue_id]
            previous = rec.status
            rec.status = status.value
            if attempts is not None:
                rec.attempts = attempts
            if last_error is not None:
                rec.last_error = last_error[:1000]
            if branch is not None:
                rec.branch = branch
            rec.updated_at = datetime.now(timezone.utc).isoformat()
            rec.history.append({"at": rec.updated_at, "from": previous, "to": rec.status})
            self._save_unlocked()
            return rec

    def summary(self) -> Dict[str, int]:
        counts: Dict[str, int] = {s.value: 0 for s in IssueStatus}
        for rec in self.records.values():
            counts[rec.status] = counts.get(rec.status, 0) + 1
        counts["total_unique"] = len(self.records)
        return counts
