"""Regression tests for Batch 1A database and library query optimizations."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from uuid import uuid4

from app.core import database
from app.core.archive_index import (
    clear_library_snapshot_cache,
    query_library,
    register_title_collation,
)
from app.models.task import Task, TaskStatus, TaskType


def test_database_root_caches_and_tracks_runtime_changes(tmp_path, monkeypatch):
    dir_a = tmp_path / "root_a"
    dir_b = tmp_path / "root_b"
    dir_a.mkdir()
    dir_b.mkdir()

    class _FakeSettings:
        def __init__(self, root: Path):
            self.data_root = str(root)

    current = _FakeSettings(dir_a)
    monkeypatch.setattr("app.core.settings.get_runtime_settings", lambda: current)
    monkeypatch.setattr(database, "_db_root", None)
    monkeypatch.setattr(database, "_resolved_root_cache", None)

    calls = 0
    real_resolve = Path.resolve

    def counting_resolve(self, strict=False):
        nonlocal calls
        calls += 1
        return real_resolve(self, strict=strict)

    monkeypatch.setattr(Path, "resolve", counting_resolve)

    first = database._database_root()
    second = database._database_root()
    assert first == dir_a.resolve() if False else first == real_resolve(dir_a)
    assert second == first
    assert calls == 1

    current.data_root = str(dir_b)
    third = database._database_root()
    assert third == real_resolve(dir_b)
    assert calls == 2


def test_query_library_snapshot_cache_invalidates_on_mutations(tmp_path, monkeypatch):
    monkeypatch.setenv("MPP_DATA_ROOT", str(tmp_path))
    database.reset_db_path(tmp_path)
    try:
        conn = database._get_conn()
        register_title_collation(conn)
        clear_library_snapshot_cache()

        snap1 = {
            "archive_id": "a1",
            "path": "a1",
            "title": "Alpha",
            "created_at": "2026-01-01T00:00:00+08:00",
            "metadata": {"status": "completed", "platform": "bilibili"},
            "has_video": True,
            "has_audio": False,
            "has_image": False,
            "processing": False,
        }
        conn.execute(
            "INSERT INTO archive_sync_index "
            "(archive_id, archive_path, fingerprint, snapshot, revision, deleted, updated_at, "
            "title, title_search, created_at, published_at, platform, content_subtype, "
            "has_video, has_audio, has_image, processing) "
            "VALUES (?, ?, 'fp1', ?, 1, 0, '2026-01-01T00:00:00+08:00', "
            "'Alpha', 'alpha', 1767196800, 0, 'bilibili', '', 1, 0, 0, 0)",
            ("a1", "a1", json.dumps(snap1)),
        )
        conn.commit()

        r1 = query_library(conn, page=1, page_size=28, unclassified=True, include_folders=True)
        assert r1["total"] == 1
        r1_cached = query_library(conn, page=1, page_size=28, unclassified=True, include_folders=True)
        assert r1_cached["total"] == 1

        # Direct SQL mutation must invalidate the snapshot cache automatically.
        snap2 = {**snap1, "archive_id": "a2", "path": "a2", "title": "Beta"}
        conn.execute(
            "INSERT INTO archive_sync_index "
            "(archive_id, archive_path, fingerprint, snapshot, revision, deleted, updated_at, "
            "title, title_search, created_at, published_at, platform, content_subtype, "
            "has_video, has_audio, has_image, processing) "
            "VALUES (?, ?, 'fp2', ?, 2, 0, '2026-01-02T00:00:00+08:00', "
            "'Beta', 'beta', 1767283200, 0, 'bilibili', '', 1, 0, 0, 0)",
            ("a2", "a2", json.dumps(snap2)),
        )
        conn.commit()

        r2 = query_library(conn, page=1, page_size=28, unclassified=True, include_folders=True)
        assert r2["total"] == 2
    finally:
        database.reset_db_path(None)


def test_find_remote_origin_tasks_filters_in_sql(tmp_path):
    database.reset_db_path(tmp_path)
    try:
        store = database.get_task_store()
        local_task = Task(id=uuid4(), task_type=TaskType.PIPELINE, source="https://example.com/1")
        remote_open = Task(
            id=uuid4(),
            task_type=TaskType.PIPELINE,
            source="https://example.com/2",
            options={"_remote_origin": {"server_url": "https://srv.test", "settled": False}},
        )
        remote_settled = Task(
            id=uuid4(),
            task_type=TaskType.PIPELINE,
            source="https://example.com/3",
            options={"_remote_origin": {"server_url": "https://srv.test", "settled": True}},
        )
        other_server = Task(
            id=uuid4(),
            task_type=TaskType.PIPELINE,
            source="https://example.com/4",
            options={"_remote_origin": {"server_url": "https://other.test", "settled": False}},
        )
        for task in (local_task, remote_open, remote_settled, other_server):
            store.save(task)

        found = store.find_remote_origin_tasks("https://srv.test")
        assert [task.id for task in found] == [remote_open.id]
    finally:
        database.reset_db_path(None)
