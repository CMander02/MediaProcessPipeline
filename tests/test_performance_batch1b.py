"""Regression tests for Batch 1B thumbnail negative cache, off-loop resolution, and media ETag/304."""

from __future__ import annotations

import json
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.routes import filesystem as filesystem_route
from app.api.routes import pipeline as pipeline_route
from app.core import database, settings as settings_module
from app.core.settings import RuntimeSettings


def _app_client(tmp_path: Path, monkeypatch) -> TestClient:
    monkeypatch.setattr(
        settings_module,
        "_runtime_settings",
        RuntimeSettings(data_root=str(tmp_path), allow_remote_filesystem=True),
    )
    database.reset_db_path(tmp_path)
    app = FastAPI()
    app.include_router(pipeline_route.router, prefix="/api")
    app.include_router(filesystem_route.router, prefix="/api")
    return TestClient(app)


def test_archive_thumbnail_negative_caches_failed_remote_url(tmp_path, monkeypatch):
    client = _app_client(tmp_path, monkeypatch)
    pipeline_route.clear_thumbnail_failure_cache()
    try:
        archive_dir = tmp_path / "remote_fail_archive"
        archive_dir.mkdir()
        (archive_dir / "metadata.json").write_text(
            json.dumps({"thumbnail": "https://img.example.test/cover.jpg"}),
            encoding="utf-8",
        )
        attempts = 0

        def fake_fetch(url: str, target_dir: Path):
            nonlocal attempts
            attempts += 1
            return None

        monkeypatch.setattr(pipeline_route, "_cache_remote_thumbnail", fake_fetch)

        first = client.get("/api/pipeline/archives/thumbnail", params={"path": str(archive_dir)})
        second = client.get("/api/pipeline/archives/thumbnail", params={"path": str(archive_dir)})
        assert first.status_code == 404
        assert second.status_code == 404
        assert attempts == 1

        # Adding a local thumbnail.jpg immediately bypasses the remote failure negative cache.
        (archive_dir / "thumbnail.jpg").write_bytes(b"\xff\xd8\xff\xd9")
        third = client.get("/api/pipeline/archives/thumbnail", params={"path": str(archive_dir)})
        assert third.status_code == 200
        assert third.content == b"\xff\xd8\xff\xd9"
    finally:
        pipeline_route.clear_thumbnail_failure_cache()
        database.reset_db_path(None)


def test_media_endpoint_returns_etag_and_304_not_modified(tmp_path, monkeypatch):
    client = _app_client(tmp_path, monkeypatch)
    try:
        image = tmp_path / "cover.jpg"
        image.write_bytes(b"\xff\xd8\xff\xe0hello")

        first = client.get("/api/filesystem/media", params={"path": str(image)})
        assert first.status_code == 200
        etag = first.headers["etag"]
        last_modified = first.headers["last-modified"]
        assert etag
        assert "max-age=3600" in first.headers["cache-control"]

        by_etag = client.get(
            "/api/filesystem/media",
            params={"path": str(image)},
            headers={"If-None-Match": etag},
        )
        assert by_etag.status_code == 304
        assert by_etag.content == b""

        by_date = client.get(
            "/api/filesystem/media",
            params={"path": str(image)},
            headers={"If-Modified-Since": last_modified},
        )
        assert by_date.status_code == 304

        # Byte range requests ignore 304 and return 206 partial content.
        ranged = client.get(
            "/api/filesystem/media",
            params={"path": str(image)},
            headers={"If-None-Match": etag, "Range": "bytes=0-3"},
        )
        assert ranged.status_code == 206
        assert len(ranged.content) == 4
    finally:
        database.reset_db_path(None)
