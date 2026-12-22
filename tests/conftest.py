"""Shared by the tests: an empty folder for runs and documents."""

import pytest

from investigator import config


@pytest.fixture
def runs(tmp_path, monkeypatch):
    """An empty runs folder."""
    monkeypatch.setattr(config, "RUNS", (tmp_path / "runs").resolve())
    monkeypatch.setattr(config, "DOCS", tmp_path / "docs")
    return config.RUNS
