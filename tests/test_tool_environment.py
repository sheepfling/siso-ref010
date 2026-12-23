"""Boundary contracts for benchmark and offline child processes."""

import os
from pathlib import Path

import pytest

from tools.siso_ref010._environment import checkout_environment, consumer_environment


def test_isolated_children_use_only_their_own_imports_and_executables(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("PATH", "parent-bin")
    monkeypatch.setenv("PYTHONPATH", "parent-src")
    monkeypatch.setenv("PYTHONHOME", "parent-home")
    monkeypatch.setenv("PIP_INDEX_URL", "https://example.invalid/private")
    monkeypatch.setenv("EXAMPLE_SECRET", "private-value")
    monkeypatch.setenv("SYSTEMROOT", "system")
    checkout = checkout_environment(tmp_path)
    consumer = consumer_environment(tmp_path / "bin")

    assert checkout["PATH"] == "parent-bin"
    assert checkout["PYTHONPATH"].split(os.pathsep) == [str(tmp_path / "src"), str(tmp_path)]
    assert consumer["PATH"] == str(tmp_path / "bin")
    assert "PYTHONPATH" not in consumer
    assert consumer["PIP_CONFIG_FILE"] == os.devnull
    for child in (checkout, consumer):
        assert child["SYSTEMROOT"] == "system"
        assert child.keys().isdisjoint({"EXAMPLE_SECRET", "PIP_INDEX_URL", "PYTHONHOME"})
    assert os.environ["PYTHONPATH"] == "parent-src"
    assert os.environ["PATH"] == "parent-bin"


def test_environment_is_resolved_per_launch(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.delenv("PATH", raising=False)
    monkeypatch.setenv("LANG", "C")
    first = checkout_environment(tmp_path)
    monkeypatch.setenv("LANG", "en_US.UTF-8")
    second = checkout_environment(tmp_path)
    assert first["PATH"] == os.defpath
    assert first["LANG"] == "C"
    assert second["LANG"] == "en_US.UTF-8"
