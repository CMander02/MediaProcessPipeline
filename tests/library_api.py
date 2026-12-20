"""Isolated HTTP/SQLite library shared by directory, sorting, cover and batch tests."""

import pytest
from app.api.routes import library, pipeline, tasks
from app.core import archive_sync, database, settings
from app.services.ingestion.platform.bilibili import collection as collections
from fastapi import FastAPI
from fastapi.testclient import TestClient

VIDEO = "https://www.bilibili.com/video/BV1DK4y1b7bY"
OTHER = "https://www.bilibili.com/video/BV1xx411c7mD"


@pytest.fixture
def api(tmp_path, monkeypatch, media_dns):
    monkeypatch.setattr(
        settings,
        "_runtime_settings",
        settings.RuntimeSettings(data_root=str(tmp_path), allow_remote_filesystem=True),
    )
    database.reset_db_path(tmp_path)
    database.init_db(tmp_path)
    sync = archive_sync.ArchiveSyncService()
    monkeypatch.setattr(archive_sync, "_sync_service", sync)

    class Queue:
        active_task_ids = set()

        async def submit(self, task_id):
            pass

    monkeypatch.setattr(tasks, "get_task_queue", Queue)
    monkeypatch.setattr(
        collections, "inspect_bilibili_collection", lambda _url: {"is_collection": False}
    )
    app = FastAPI()
    for router in (library.router, pipeline.router, tasks.router):
        app.include_router(router, prefix="/api")
    try:
        with TestClient(app) as client:
            yield client, tmp_path, sync
    finally:
        database.close_db()


def imported(client, sources, **options):
    response = client.post("/api/tasks/import", json={"sources": sources, **options})
    assert response.status_code == 200, response.text
    return response.json()["items"]


def folder(client, name="数学 🎤"):
    response = client.post("/api/library/folders", json={"name": name})
    assert response.status_code == 200, response.text
    return response.json()["id"]
