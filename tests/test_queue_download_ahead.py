"""A busy compute stage must not occupy a download worker."""

import asyncio
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from app.core import database, queue, settings
from app.models import Task, TaskStatus, TaskType


@pytest.fixture
def workers(tmp_path, monkeypatch):
    runtime = settings.RuntimeSettings(data_root=str(tmp_path), max_download_concurrency=2)
    monkeypatch.setattr(settings, "_runtime_settings", runtime)
    monkeypatch.setattr(queue, "_flush_gpu_models", lambda: None)
    monkeypatch.setattr(queue, "_release_transcription_models", lambda: None)
    database.reset_db_path(tmp_path)
    try:
        yield queue.TaskQueue(), database.get_task_store(), runtime
    finally:
        database.reset_db_path()


@pytest.mark.asyncio
@pytest.mark.parametrize("overlap", [False, True])
async def test_downloads_continue_while_compute_busy(workers, overlap):
    work, store, runtime = workers
    runtime.pipeline_overlap = overlap
    busy, release, two_active, finish = (asyncio.Event() for _ in range(4))
    first = Task(task_type=TaskType.PIPELINE, source="first.wav")
    next_tasks = [
        Task(task_type=TaskType.PIPELINE, source=f"https://example.com/{i}") for i in range(3)
    ]
    downloaded, computed = [], []

    async def pipeline(task_id, download, transcribe=False):
        if task_id == first.id:
            busy.set()
            await release.wait()
        elif download:
            downloaded.append(task_id)
            if len(downloaded) == 2:
                two_active.set()
            await finish.wait()
            await work.advance_to_gpu(task_id)
        else:
            computed.append(task_id)

    work.set_pipeline(pipeline)
    await work.start()
    try:
        store.save(first)
        await work.submit(first.id)
        await asyncio.wait_for(busy.wait(), 3)
        for task in next_tasks:
            store.save(task)
            await work.submit(task.id)
        await asyncio.wait_for(two_active.wait(), 3)
        assert len(work.download_task_ids) == 2 and work.download_count == 3
        finish.set()
        await asyncio.wait_for(work._download_queue.join(), 3)
        assert downloaded == [t.id for t in next_tasks]
        assert not computed
        assert await work.cancel(next_tasks[1].id)
        release.set()
        await asyncio.wait_for(work._gpu_queue.join(), 3)
        assert computed == [next_tasks[0].id, next_tasks[2].id]
    finally:
        finish.set()
        release.set()
        await work.stop()


@pytest.mark.asyncio
async def test_download_handoff_is_visible_and_cancellable_during_cleanup(workers):
    work, store, _ = workers
    task = Task(task_type=TaskType.PIPELINE, source="https://example.com/video")
    handed_off, cleanup = asyncio.Event(), asyncio.Event()
    calls = []

    async def pipeline(task_id, download, transcribe=False):
        calls.append(download)
        if download:
            await work.advance_to_gpu(task_id)
            handed_off.set()
            await cleanup.wait()

    work.set_pipeline(pipeline)
    await work.start()
    try:
        store.save(task)
        await work.submit(task.id)
        await asyncio.wait_for(handed_off.wait(), 3)
        await asyncio.sleep(0)
        assert work.get_queue_snapshot() == [task.id]
        assert work.gpu_task_id is None
        assert await work.pause(task.id)
        cleanup.set()
        await asyncio.wait_for(work._download_queue.join(), 3)
        await asyncio.wait_for(work._gpu_queue.join(), 3)
        assert store.get(task.id).status == TaskStatus.PAUSED
        assert calls == [True]
    finally:
        cleanup.set()
        await work.stop()
