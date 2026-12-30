"""Shared fixtures for dry-run tests."""

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from migproto.dry_run import preflight


STRICT = Path(__file__).resolve().parents[2] / "research/scenarios/proposals/strict"


@pytest.fixture
def dry(monkeypatch):
    monkeypatch.setattr(preflight, "FACTS", True)
    monkeypatch.setattr(preflight, "INSERTS", True)
    monkeypatch.setattr(preflight, "RACE", True)
    monkeypatch.setattr(preflight, "manage", lambda *a, **k: SimpleNamespace(
        returncode=0, stdout="", stderr=""))
    models = {"account_user": {"id", "email"},
              "account_customerprofile": {"user_id", "note", "language_code"}}

    def go(scenario, name):
        monkeypatch.setattr(preflight, "model_columns", lambda version, table, *a: frozenset(
            models[table] | ({"customer_note"} if scenario == "rename-note" else set())))
        folder = STRICT if scenario == "rename-note" else STRICT / scenario
        return preflight.dry_run(scenario, json.loads((folder / f"{name}.json").read_text()))
    return go
