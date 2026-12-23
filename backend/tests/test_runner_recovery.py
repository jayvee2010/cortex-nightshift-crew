"""Crash/restart fixtures; no model or external API requests."""
from pathlib import Path
import pytest
from backend.nightshift.runner import _append_log, load_checkpoint


def test_log_is_idempotent_across_process_restarts(tmp_path: Path):
    path = tmp_path / "run.jsonl"
    first = {"cycle_id": "NS-123", "timestamp": "2026-12-23T00:00:00Z"}
    assert _append_log(path, first) is True
    assert _append_log(path, {**first, "timestamp": "2026-12-23T00:01:00Z"}) is False
    assert len(path.read_text().splitlines()) == 1


def test_corrupted_checkpoint_never_silently_resets(tmp_path: Path):
    path = tmp_path / "checkpoint.json"
    path.write_text('{"broken":', encoding="utf-8")
    with pytest.raises(RuntimeError, match="Checkpoint corrupt"):
        load_checkpoint(path)
    assert path.read_text() == '{"broken":'


def test_corrupt_log_is_not_overwritten(tmp_path: Path):
    path = tmp_path / "run.jsonl"
    path.write_text('{"notjson"', encoding="utf-8")
    with pytest.raises(RuntimeError, match="Run log is corrupt"):
        _append_log(path, {"cycle_id": "NS-9"})
    assert path.read_text() == '{"notjson"'
