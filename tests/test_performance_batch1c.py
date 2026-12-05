"""Regression tests for Batch 1C startup, static caching, gzip, staging sweep, and lazy imports."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import PlainTextResponse
from fastapi.testclient import TestClient

from app.core import database, settings as settings_module
from app.main import ImmutableStaticFiles, _SafeGZipMiddleware
from app.services.cleanup import CleanupService


def test_immutable_static_assets_and_safe_gzip_middleware(tmp_path):
    assets_dir = tmp_path / "assets"
    assets_dir.mkdir()
    bundle = assets_dir / "index-abc123.js"
    bundle.write_text("console.log('hello');\n" * 200, encoding="utf-8")

    app = FastAPI()
    app.add_middleware(_SafeGZipMiddleware, minimum_size=1024)
    app.mount("/assets", ImmutableStaticFiles(directory=str(assets_dir)), name="static")

    @app.get("/api/tasks/events")
    async def events():
        return PlainTextResponse("data: ping\n\n" * 200, media_type="text/event-stream")

    client = TestClient(app)

    asset_resp = client.get("/assets/index-abc123.js", headers={"Accept-Encoding": "gzip"})
    assert asset_resp.status_code == 200
    assert asset_resp.headers["cache-control"] == "public, max-age=31536000, immutable"
    assert asset_resp.headers.get("content-encoding") == "gzip"

    sse_resp = client.get(
        "/api/tasks/events",
        headers={"Accept-Encoding": "gzip", "Accept": "text/event-stream"},
    )
    assert sse_resp.status_code == 200
    assert "content-encoding" not in sse_resp.headers


def test_sweep_stale_staging_skips_task_load_and_root_scan_when_empty(tmp_path, monkeypatch):
    rt = settings_module.RuntimeSettings(data_root=str(tmp_path))
    monkeypatch.setattr(settings_module, "_runtime_settings", rt)
    database.reset_db_path(tmp_path)
    try:
        (tmp_path / "unrelated_archive").mkdir()
        store = database.get_task_store()

        def fail_list(*args, **kwargs):
            raise AssertionError("store.list should not be called when staging has no stale dirs")

        monkeypatch.setattr(store, "list", fail_list)

        result = CleanupService().cleanup_orphaned_files(include_unclassified=False)
        assert result["cleaned"] == []
        assert result["unclassified"] == []
    finally:
        database.reset_db_path(None)


def test_importing_app_main_does_not_eagerly_import_numpy():
    backend_dir = Path(__file__).resolve().parents[1] / "backend"
    code = "import sys, app.main; print('numpy' in sys.modules)"
    completed = subprocess.run(
        [sys.executable, "-c", code],
        cwd=str(backend_dir),
        capture_output=True,
        text=True,
        check=True,
    )
    assert completed.stdout.strip().splitlines()[-1] == "False"
