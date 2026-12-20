"""Keep test workers independent of the user's MPP workspace and each other."""

import json
import logging
import socket
import tempfile
from pathlib import Path

import pytest


def pytest_configure(config):
    # app.main opens its logs while pytest collects modules, before fixtures run.
    from app.core import paths

    home = tempfile.TemporaryDirectory(prefix="mpp-pytest-")
    root = Path(home.name)
    settings = root / "config.json"
    settings.write_text(json.dumps({"data_root": str(root / "library")}), encoding="utf-8")
    patch = pytest.MonkeyPatch()
    patch.setattr(paths, "CONFIG_FILE", settings)

    def close_workspace():
        from app.core import database

        database.close_db()
        for handler in logging.root.handlers.copy():
            if isinstance(handler, logging.FileHandler) and Path(
                handler.baseFilename
            ).is_relative_to(root):
                logging.root.removeHandler(handler)
                handler.close()
        patch.undo()
        home.cleanup()

    config.add_cleanup(close_workspace)


@pytest.fixture
def media_dns(monkeypatch):
    """Use deterministic DNS for submission fixtures. URL validation still runs."""
    resolve = socket.getaddrinfo

    def lookup(host, port, *args, **kwargs):
        if host in {"bilibili.com", "www.bilibili.com", "m.bilibili.com", "b23.tv", "example.com"}:
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", port))]
        return resolve(host, port, *args, **kwargs)

    monkeypatch.setattr(socket, "getaddrinfo", lookup)
