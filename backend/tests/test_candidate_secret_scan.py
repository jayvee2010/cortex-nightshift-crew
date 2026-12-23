"""Source-scoped secret scanning with synthetic files only."""
from pathlib import Path
from backend.nightshift.scan_workspace import scan_candidate


def test_clean_candidate_is_accepted(tmp_path: Path):
    f = tmp_path / "README.md"
    f.write_text("Updated documentation for a safe command.")
    assert scan_candidate(f) == 0


def test_secret_like_candidate_is_blocked(tmp_path: Path):
    f = tmp_path / "config.txt"
    f.write_text("github_token = \"ghp_" + "AbCdEf1234567890GhIjKlMn" + "\"")
    assert scan_candidate(f) == 1


def test_missing_or_symlink_target_fails_closed(tmp_path: Path):
    missing = tmp_path / "missing.md"
    assert scan_candidate(missing) == 2
    f = tmp_path / "source.md"
    f.write_text("clean")
    link = tmp_path / "link.md"
    link.symlink_to(f)
    assert scan_candidate(link) == 2
