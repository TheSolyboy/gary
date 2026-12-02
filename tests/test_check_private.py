"""The guard that keeps private words out of the repo (scripts/check_private.py)."""

from __future__ import annotations

import importlib.util
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("check_private", REPO / "scripts/check_private.py")
check = importlib.util.module_from_spec(spec)
spec.loader.exec_module(check)


def test_the_repo_names_nothing_private():
    assert check.findings(check.tracked_files()) == []


def test_it_finds_a_blocked_word_and_ignores_others(tmp_path, monkeypatch):
    monkeypatch.setattr(check, "BLOCKED", frozenset({check.digest("secretname")}))
    monkeypatch.setattr(check, "ROOT", tmp_path)
    (tmp_path / "a.md").write_text("fine line\nhello SecretName here\n", encoding="utf-8")
    (tmp_path / "b.bin").write_bytes(b"\0secretname")
    assert check.findings([tmp_path / "a.md", tmp_path / "b.bin"]) == ["a.md:2"]
