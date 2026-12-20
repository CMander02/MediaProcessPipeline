"""Regression tests for TLS initialization in the daemon's background polling loops."""

import asyncio
import ssl
import sys
import threading
from pathlib import Path
from types import SimpleNamespace

import certifi
import httpx
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from app.core import network, settings  # noqa: E402
from app.services import remote_archive_upload, remote_task_worker  # noqa: E402
from app.services.remote_archive_pull import RemoteArchivePullService  # noqa: E402
from app.services.remote_archive_upload import RemoteArchiveUploadService  # noqa: E402


@pytest.fixture(autouse=True)
def reset_context(monkeypatch):
    monkeypatch.setattr(network, "_remote_tls", None)


@pytest.mark.asyncio
async def test_pollers_load_trust_roots_once_off_loop_and_keep_headers_separate(
    tmp_path, monkeypatch
):
    server = "https://remote.example"
    runtime = settings.RuntimeSettings(
        data_root=str(tmp_path),
        remote_sync_enabled=True,
        remote_server_url=server,
        remote_api_token="first-token",
        network_proxy="http://proxy.example:3128",
    )
    monkeypatch.setattr(settings, "_runtime_settings", runtime)
    monkeypatch.setattr(remote_task_worker.execution, "host_capabilities", lambda: {})
    store = SimpleNamespace(find_remote_origin_tasks=lambda _: [])
    queue = SimpleNamespace(active_task_ids=set(), pending_count=0)
    monkeypatch.setattr(remote_task_worker, "get_task_store", lambda: store)
    monkeypatch.setattr(remote_task_worker, "get_task_queue", lambda: queue)

    loop_thread = threading.get_ident()
    loads = []
    requests = []
    create_context = ssl.create_default_context

    def record_load(*args, **kwargs):
        loads.append(threading.get_ident())
        return create_context(*args, **kwargs)

    async def respond(self, request):
        requests.append((request.url.path, request.headers.get("Authorization")))
        return httpx.Response(503)

    monkeypatch.setattr(ssl, "create_default_context", record_load)
    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", respond)
    worker = remote_task_worker.RemoteTaskWorker()
    results = await asyncio.gather(
        RemoteArchiveUploadService._check_server_health(server),
        RemoteArchivePullService().sync_once(),
        worker.tick(runtime),
        return_exceptions=True,
    )
    assert all(isinstance(result, httpx.HTTPStatusError) for result in results)
    assert sorted(requests) == [
        ("/api/execution/poll", "Bearer first-token"),
        ("/api/sync/status", "Bearer first-token"),
        ("/health", None),
    ]

    runtime.remote_api_token = "new-token"
    with pytest.raises(httpx.HTTPStatusError):
        await worker.tick(runtime)
    assert requests[-1] == ("/api/execution/poll", "Bearer new-token")
    assert len(loads) == 1
    assert loads[0] != loop_thread


def test_remote_client_refreshes_proxy_and_trust_settings(tmp_path, monkeypatch):
    server = "https://remote.example"
    bundle = tmp_path / "ca.pem"
    with open(certifi.where(), "rb") as source:
        first_cert = source.read().split(b"-----END CERTIFICATE-----", 1)[0]
    bundle.write_bytes(first_cert + b"-----END CERTIFICATE-----\n")
    monkeypatch.setenv("SSL_CERT_FILE", str(bundle))
    monkeypatch.setattr(network, "runtime_proxy_url", lambda: None)
    context = network.remote_httpx_client_kwargs(server)["verify"]
    assert context.verify_mode == ssl.CERT_REQUIRED
    assert context.check_hostname
    assert context.cert_store_stats()["x509"] == 1
    assert network.remote_httpx_client_kwargs(server)["verify"] is context

    # Replacing the bundle must not silently retain the old trust roots.
    bundle.write_text("invalid certificate", encoding="ascii")
    with pytest.raises(ssl.SSLError):
        network.remote_httpx_client_kwargs(server)

    monkeypatch.setattr(network, "runtime_proxy_url", lambda: "http://new-proxy.example")
    options = network.remote_httpx_client_kwargs(server)
    assert options["proxy"] == "http://new-proxy.example"
    assert options["trust_env"] is False
    assert options["verify"] is not context
    assert options["verify"].verify_mode == ssl.CERT_REQUIRED
    assert options["verify"].check_hostname
    assert network.remote_httpx_client_kwargs("http://localhost:18000")["proxy"] is None


def test_custom_ca_directory_is_not_cached(tmp_path, monkeypatch):
    monkeypatch.setattr(network, "runtime_proxy_url", lambda: None)
    monkeypatch.delenv("SSL_CERT_FILE", raising=False)
    monkeypatch.setenv("SSL_CERT_DIR", str(tmp_path))
    first = network.remote_httpx_client_kwargs("https://remote.example")
    second = network.remote_httpx_client_kwargs("https://remote.example")
    assert first["verify"] is not second["verify"]


@pytest.mark.asyncio
async def test_idle_upload_scan_does_not_block_the_event_loop(tmp_path, monkeypatch):
    runtime = settings.RuntimeSettings(
        data_root=str(tmp_path),
        remote_sync_enabled=True,
        remote_server_url="https://remote.example",
    )
    loop_thread = threading.get_ident()
    calls = []

    def list_completed(**kwargs):
        calls.append(threading.get_ident())
        return []

    monkeypatch.setattr(remote_archive_upload, "_library_revision", lambda: 0)
    service = RemoteArchiveUploadService(store_getter=lambda: SimpleNamespace(list=list_completed))
    assert await service.sync_once(runtime) is False
    assert len(calls) == 1
    assert calls[0] != loop_thread
