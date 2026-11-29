import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import httpx
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'backend'))
from app.services.ingestion.platform.bilibili import api, auth, dash, login


def test_anonymous_api_never_loads_stored_cookie(monkeypatch):
    monkeypatch.setattr(api, 'get_cookie', Mock(side_effect=AssertionError('stale cookie')))
    calls = []
    monkeypatch.setattr(api, 'http_json', lambda url, **kw: calls.append((url, kw)) or {'data': {}})
    api.view('BVtest', cookie='')
    api.playurl('BVtest', 1, 2, qn=16, fnval=1, cookie='')
    assert all(kw['cookie'] == '' for _, kw in calls)
    assert '/x/player/playurl?' in calls[1][0]
    assert 'qn=16' in calls[1][0]


@pytest.mark.parametrize('logged_in', [True, False])
def test_download_recovers_with_fresh_anonymous_progressive(monkeypatch, tmp_path, logged_in):
    check = Mock(return_value=logged_in)
    monkeypatch.setattr(auth, 'is_logged_in', check)
    monkeypatch.setattr(auth, 'get_cookie', lambda: 'SESSDATA=old')
    view = Mock(return_value={'title': '访谈', 'aid': 1, 'pages': [
        {'page': 1, 'cid': 10}, {'page': 2, 'cid': 20, 'duration': 120}]})
    monkeypatch.setattr(api, 'view', view)
    play = Mock(side_effect=[{'dash': {'video': [{'id': 64, 'baseUrl': 'video'}],
                                      'audio': [{'id': 1, 'baseUrl': 'audio'}]}},
                             {'quality': 16, 'durl': [{'url': 'progressive'}]}])
    monkeypatch.setattr(api, 'playurl', play)
    transfers = []
    def transfer(url, backups, dest, title, referer, cookie):
        transfers.append((url, cookie))
        dest.write_bytes(b'partial')
        if url == 'audio':
            raise dash.DownloadError('SSL EOF')
    monkeypatch.setattr(dash, '_try_download_with_backup', transfer)
    def mux(command, **kwargs):
        Path(command[-1]).write_bytes(b'mp4')
        return SimpleNamespace(returncode=0)
    monkeypatch.setattr(dash.subprocess, 'run', mux)
    result, info = dash.download_video('BVtest', tmp_path, page_number=2)
    assert result.read_bytes() == b'mp4'
    assert info['actual_qn'] == 16 and info['cid'] == 20
    assert check.call_count == 1
    assert play.call_args.kwargs == {'qn': 16, 'fnval': 1, 'cookie': ''}
    assert transfers[-1] == ('progressive', '')
    assert not list(tmp_path.glob('*.m4s'))
    assert view.call_args.kwargs['cookie'] == ('SESSDATA=old' if logged_in else '')


def test_tls_eof_retries_on_a_fresh_connection(monkeypatch, tmp_path):
    transfer = Mock(side_effect=[httpx.ConnectError("TLS EOF"), None])
    monkeypatch.setattr(dash, "_download_stream", transfer)
    dash._try_download_with_backup("https://cdn.test/a", [], tmp_path / "a", "audio", "ref")
    assert transfer.call_count == 2


def test_download_assembles_bounded_ranges(monkeypatch, tmp_path):
    requests = []
    monkeypatch.setattr(dash, "_RANGE_SIZE", 4)

    def respond(request):
        byte_range = request.headers["Range"]
        requests.append(byte_range)
        start, end = map(int, byte_range.removeprefix("bytes=").split("-"))
        end = min(end, 9)
        body = b"0123456789"[start:end + 1]
        return httpx.Response(
            206, headers={"Content-Range": f"bytes {start}-{end}/10"}, stream=httpx.ByteStream(body)
        )

    monkeypatch.setattr(
        dash, "httpx_client_kwargs", lambda _: {"transport": httpx.MockTransport(respond)}
    )
    dest = tmp_path / "video.m4s"
    dash._download_stream("https://cdn.test/a", dest, "video", "ref")
    assert requests == ["bytes=0-3", "bytes=4-7", "bytes=8-9"]
    assert dest.read_bytes() == b"0123456789"


@pytest.mark.parametrize(
    ("content_range", "body", "error"),
    [("bytes 1-4/8", b"1234", "invalid Content-Range"),
     ("bytes 0-3/8", b"012", "Incomplete download")],
)
def test_download_rejects_invalid_range(monkeypatch, tmp_path, content_range, body, error):
    def respond(request):
        return httpx.Response(
            206, headers={"Content-Range": content_range}, stream=httpx.ByteStream(body)
        )

    monkeypatch.setattr(dash, "_RANGE_SIZE", 4)
    monkeypatch.setattr(
        dash, "httpx_client_kwargs", lambda _: {"transport": httpx.MockTransport(respond)}
    )
    dest = tmp_path / "video.m4s"
    with pytest.raises(RuntimeError, match=error):
        dash._download_stream("https://cdn.test/a", dest, "video", "ref")
    assert not dest.exists()


def test_disk_failure_does_not_retry_network(monkeypatch, tmp_path):
    transfer = Mock(side_effect=OSError("disk full"))
    monkeypatch.setattr(dash, "_download_stream", transfer)
    with pytest.raises(OSError):
        dash._try_download_with_backup("url", ["backup"], tmp_path / "a", "audio", "ref")
    transfer.assert_called_once()


@pytest.mark.parametrize("error_type", [httpx.RemoteProtocolError, httpx.ReadTimeout])
def test_interrupted_body_tries_backup_and_removes_partial(monkeypatch, tmp_path, error_type):
    dest = tmp_path / "audio.m4s"
    requests = []

    class InterruptedStream(httpx.SyncByteStream):
        def __iter__(self):
            yield b"partial"
            raise error_type("incomplete body")

    def respond(request):
        requests.append(request.url.host)
        assert dest.stat().st_size == 0
        if request.url.host == "primary.test":
            return httpx.Response(200, stream=InterruptedStream())
        return httpx.Response(200, stream=httpx.ByteStream(b"complete"))

    monkeypatch.setattr(dash, "_CHUNK_SIZE", 4)
    monkeypatch.setattr(
        dash, "httpx_client_kwargs", lambda _: {"transport": httpx.MockTransport(respond)}
    )
    dash._try_download_with_backup(
        "https://primary.test/a", ["https://backup.test/a"], dest, "audio", "ref"
    )
    assert requests == ["primary.test", "primary.test", "backup.test"]
    assert dest.read_bytes() == b"complete"


def test_all_interrupted_urls_raise_download_error(monkeypatch, tmp_path):
    transfer = Mock(side_effect=httpx.RemoteProtocolError("incomplete body"))
    monkeypatch.setattr(dash, "_download_stream", transfer)
    with pytest.raises(dash.DownloadError, match="All 2 download URLs failed"):
        dash._try_download_with_backup("url", ["backup"], tmp_path / "a", "audio", "ref")
    assert [call.args[0] for call in transfer.call_args_list] == ["url", "url", "backup", "backup"]


def qr_service(monkeypatch, responses):
    service = login.BilibiliLoginService()
    def handler(request):
        return httpx.Response(200, json=responses.pop(0), request=request)
    monkeypatch.setattr(service, '_client', lambda: httpx.Client(transport=httpx.MockTransport(handler)))
    saved = Mock()
    monkeypatch.setattr(login, 'patch_runtime_settings', saved)
    return service, saved


def test_qr_states_and_credentials_persist_only_after_confirmation(monkeypatch):
    responses = [{'code': 0, 'data': {'url': 'https://passport.bilibili.com/qr', 'qrcode_key': 'secret'}},
                 *[{'code': 0, 'data': {'code': code}} for code in (86101, 86090)],
                 {'code': 0, 'data': {'code': 0, 'url': 'https://www.bilibili.com/?SESSDATA=a%2Cb&bili_jct=csrf&DedeUserID=123'}},
                 {'code': 0, 'data': {'isLogin': True, 'mid': 123}}]
    service, saved = qr_service(monkeypatch, responses)
    qr = service.generate()
    assert qr['image'].startswith('data:image/svg+xml;base64,')
    assert 'secret' not in str(qr)
    assert service.poll(qr['session_id'])['state'] == 'waiting'
    assert service.poll(qr['session_id'])['state'] == 'scanned'
    saved.assert_not_called()
    result = service.poll(qr['session_id'])
    assert result == {'state': 'success', 'message': '登录成功，凭据已保存', 'uid': '123'}
    saved.assert_called_once_with({'bilibili_sessdata': 'a%2Cb', 'bilibili_bili_jct': 'csrf', 'bilibili_dede_user_id': '123'})
    assert service.poll(qr['session_id']) == result
    assert 'credentials' not in service._sessions[qr['session_id']]


def test_qr_missing_credentials_does_not_overwrite_login(monkeypatch):
    service, saved = qr_service(monkeypatch, [
        {'code': 0, 'data': {'url': 'https://passport.bilibili.com/qr', 'qrcode_key': 'secret'}},
        {'code': 0, 'data': {'code': 0, 'url': ''}}])
    qr = service.generate()
    with pytest.raises(RuntimeError, match='凭据不完整'):
        service.poll(qr['session_id'])
    saved.assert_not_called()


def test_expired_and_unknown_sessions_do_not_request_bilibili(monkeypatch):
    service, saved = qr_service(monkeypatch, [])
    service._sessions['old'] = {'key': 'secret', 'expires': 0}
    assert service.poll('old')['state'] == 'expired'
    assert service.poll('unknown')['state'] == 'expired'
    saved.assert_not_called()
