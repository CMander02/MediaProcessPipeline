"""Tests for `mpp update install` Release installer workflow."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from types import SimpleNamespace

from typer.testing import CliRunner

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))

from app.cli.commands import system as system_cmd  # noqa: E402
from app.cli.main import app  # noqa: E402


def test_update_install_dry_run_verifies_windows_setup_and_skips_exec(monkeypatch, tmp_path):
    setup = tmp_path / "MPP-Desktop-0.8.0-Setup.exe"
    setup.write_bytes(b"fake-setup")

    class FakeChecker:
        async def download(self, asset_name=None):
            return {
                "path": str(setup),
                "sha256": "a" * 64,
                "asset_name": setup.name,
                "version": "0.8.0",
                "instructions": "run setup",
            }

    monkeypatch.setattr(system_cmd, "get_update_checker", lambda: FakeChecker())
    monkeypatch.setattr(sys, "platform", "win32")

    runner = CliRunner()
    res = runner.invoke(app, ["--local", "--json", "update", "install", "--dry-run"])
    assert res.exit_code == 0, res.output
    payload = json.loads(res.output)
    assert payload["data"]["installed"] is False
    assert payload["data"]["dry_run"] is True
    assert payload["data"]["command"] == [str(setup), "/S"]


def test_update_install_runs_silent_nsis_and_rejects_non_setup_asset(monkeypatch, tmp_path):
    setup = tmp_path / "MPP-Desktop-0.8.0-Setup.exe"
    setup.write_bytes(b"fake-setup")
    launched: list[list[str]] = []

    class FakeChecker:
        def __init__(self, asset_name):
            self.asset_name = asset_name

        async def download(self, asset_name=None):
            return {
                "path": str(tmp_path / self.asset_name),
                "sha256": "b" * 64,
                "asset_name": self.asset_name,
                "version": "0.8.0",
                "instructions": "run setup",
            }

    import subprocess

    monkeypatch.setattr(
        subprocess,
        "run",
        lambda cmd, **kwargs: (launched.append(list(cmd)) or SimpleNamespace(returncode=0)),
    )
    monkeypatch.setattr(sys, "platform", "win32")

    runner = CliRunner()
    monkeypatch.setattr(system_cmd, "get_update_checker", lambda: FakeChecker(setup.name))
    ok = runner.invoke(app, ["--local", "--json", "update", "install"])
    assert ok.exit_code == 0, ok.output
    assert launched == [[str(setup), "/S"]]
    assert json.loads(ok.output)["data"]["installed"] is True

    monkeypatch.setattr(
        system_cmd,
        "get_update_checker",
        lambda: FakeChecker("MPP-Desktop-0.8.0-win-x64-Portable.exe"),
    )
    rejected = runner.invoke(app, ["--local", "--json", "update", "install"])
    assert rejected.exit_code == 2
