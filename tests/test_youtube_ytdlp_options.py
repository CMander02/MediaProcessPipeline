import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))

from app.core.settings import RuntimeSettings  # noqa: E402
from app.services.ingestion import ytdlp  # noqa: E402


def _clear_proxy_env(monkeypatch):
    for key in ("HTTPS_PROXY", "https_proxy", "ALL_PROXY", "all_proxy", "HTTP_PROXY", "http_proxy"):
        monkeypatch.delenv(key, raising=False)


def test_youtube_proxy_setting_is_passed_to_ytdlp(monkeypatch):
    _clear_proxy_env(monkeypatch)
    monkeypatch.setattr("app.services.ingestion.ytdlp_options.shared_runtime_proxy_url", lambda: None)
    monkeypatch.setattr(
        "app.services.ingestion.ytdlp_options.get_runtime_settings",
        lambda: RuntimeSettings(youtube_proxy="127.0.0.1:7897"),
    )

    assert ytdlp.ytdlp_base_opts()["proxy"] == "http://127.0.0.1:7897"


def test_empty_youtube_proxy_uses_shared_runtime_proxy(monkeypatch):
    _clear_proxy_env(monkeypatch)
    monkeypatch.setattr("app.services.ingestion.ytdlp_options.shared_runtime_proxy_url", lambda: "http://127.0.0.1:7897")
    monkeypatch.setattr("app.services.ingestion.ytdlp_options.get_runtime_settings", lambda: RuntimeSettings(youtube_proxy=""))

    assert ytdlp.youtube_proxy_url() == "http://127.0.0.1:7897"


def test_youtube_network_errors_are_classified():
    error = RuntimeError(
        "Unable to download API page: HTTPSConnection(host='www.youtube.com', port=443): "
        "Failed to establish a new connection: [WinError 10061]"
    )

    assert ytdlp.is_youtube_network_error(error, "https://www.youtube.com/watch?v=DPe_srf0GlI")
    assert not ytdlp.is_youtube_network_error(error, "https://www.bilibili.com/video/BV123")


def test_youtube_log_does_not_expose_signed_urls_or_headers(monkeypatch):
    from app.services.ingestion import ytdlp_options

    messages = []
    monkeypatch.setattr(ytdlp_options, "log_event", lambda *args, message: messages.append(message))
    raw = "HTTP Error 429: https://example.org/timedtext?signature=private\nCookie: SID=private"
    logger = ytdlp_options._YtdlpLogger()
    logger.error(raw)
    assert "429" in messages[-1]
    assert "private" not in messages[-1]
    assert "private" not in logger.network_error_summary()
    assert "private" not in str(ytdlp_options._youtube_network_error("", RuntimeError(raw)))


def test_youtube_rate_limit_errors_are_classified():
    error = RuntimeError("Unable to download webpage: HTTP Error 429: Too Many Requests")

    assert ytdlp.is_youtube_network_error(error, "https://www.youtube.com/watch?v=gQgKkUsx5q0")


@pytest.mark.parametrize("apostrophe", ["'", "’"])
def test_youtube_access_challenge_requires_user_action(apostrophe):
    from app.services.ingestion.ytdlp_options import raise_youtube_access_error

    error = RuntimeError(f"Sign in to confirm you{apostrophe}re not a bot")
    with pytest.raises(ytdlp.YoutubeAccessError, match="人机验证"):
        raise_youtube_access_error(error, "https://www.youtube.com/watch?v=ZAzWPE9CItg")
    raise_youtube_access_error(error, "https://example.com/video")
    raise_youtube_access_error(RuntimeError("No video formats found"), "https://youtu.be/ZAzWPE9CItg")


@pytest.mark.parametrize("operation", ["video", "audio", "metadata", "subtitle_probe", "subtitle_download"])
def test_access_challenge_stops_media_and_subtitle_fallbacks(monkeypatch, tmp_path, operation):
    from unittest.mock import Mock

    challenge = RuntimeError("ERROR: [youtube] ZAzWPE9CItg: Sign in to confirm you’re not a bot")
    extract = Mock(side_effect=challenge)
    if operation == "subtitle_download":
        extract.side_effect = None
        extract.return_value = {"subtitles": {"en": [{}]}, "automatic_captions": {"zh": [{}]}}
    download_call = Mock(side_effect=challenge)

    class FakeYoutubeDL:
        extract_info = staticmethod(extract)
        params = {}
        process_ie_result = staticmethod(download_call)

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

    monkeypatch.setattr("app.services.ingestion.public_ytdlp.public_youtube_dl", lambda _opts: FakeYoutubeDL())
    service = ytdlp.YtdlpService()
    url = "https://www.youtube.com/watch?v=ZAzWPE9CItg"
    with pytest.raises(ytdlp.YoutubeAccessError, match="下载已停止"):
        if operation == "video":
            service.download(url, tmp_path)
        elif operation == "audio":
            service._download_audio_only(url, tmp_path, "fixture")
        elif operation == "metadata":
            service.fetch_metadata(url)
        else:
            service.download_subtitles(url, tmp_path)
    extract.assert_called_once()
    assert download_call.call_count == (1 if operation == "subtitle_download" else 0)


def test_ytdlp_base_opts_routes_output_to_logger(monkeypatch):
    _clear_proxy_env(monkeypatch)
    monkeypatch.setattr("app.services.ingestion.ytdlp_options.shared_runtime_proxy_url", lambda: None)
    monkeypatch.setattr("app.services.ingestion.ytdlp_options.get_runtime_settings", lambda: RuntimeSettings(youtube_proxy=""))

    opts = ytdlp.ytdlp_base_opts()

    assert "logger" in opts
    assert opts["noprogress"] is True
    assert opts["no_color"] is True


def test_ytdlp_logger_captures_rate_limit_warning():
    logger = ytdlp._YtdlpLogger()

    logger.warning("[youtube] Unable to download webpage: HTTP Error 429: Too Many Requests")

    assert logger.has_youtube_network_error("https://www.youtube.com/watch?v=gQgKkUsx5q0")
    assert "429" in logger.network_error_summary()


def test_subtitle_rate_limit_falls_back_to_media_download_and_asr(monkeypatch, tmp_path):
    import yt_dlp

    class FakeYoutubeDL:
        def __init__(self, opts):
            self.opts = self.params = opts

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def extract_info(self, _url, download=False, process=False):
            assert download is False
            return {
                "subtitles": {},
                "automatic_captions": {"zh-Hans": [{}]},
            }

        def process_ie_result(self, info, download):
            raise RuntimeError("Unable to download video subtitles for 'zh-Hans': HTTP Error 429: Too Many Requests")

    monkeypatch.setattr(yt_dlp, "YoutubeDL", FakeYoutubeDL)
    service = ytdlp.YtdlpService()

    result = service.download_subtitles(
        "https://www.youtube.com/watch?v=vif8NQcjVf0",
        tmp_path,
        ["zh-Hans"],
    )

    assert result["subtitle_path"] is None
    assert result["subtitle_engine"] == "yt-dlp"
    assert result["diagnostics"] == [{
        "stage": "subtitle",
        "status": "failed",
        "reason": "rate_limited",
        "detail": result["diagnostics"][0]["detail"],
        "fallback": "media_download_asr",
    }]
    assert "429" in result["diagnostics"][0]["detail"]


@pytest.mark.asyncio
async def test_youtube_zh_translation_beats_english_cc_without_language_llm(tmp_path, monkeypatch):
    from app.core.pipeline_steps.transcript import (
        _save_all_tracks_as_transcripts,
        _select_polish_track,
    )
    from app.services.ingestion import subtitles

    runtime = RuntimeSettings(subtitle_languages="zh,en")
    monkeypatch.setattr(subtitles, "get_runtime_settings", lambda: runtime)
    info = {
        "subtitles": {"en": [{"url": "https://example.org/cc?lang=en"}]},
        "automatic_captions": {
            "de-zh-Hans": [{"url": "https://example.org/cc?lang=zh-Hans&tlang=de"}],
            "zh-Hant-en": [{"url": "https://example.org/cc?lang=en&tlang=zh-Hant"}],
            "zh-Hans-en": [{"url": "https://example.org/cc?lang=en&tlang=zh-Hans"}],
        },
    }

    class FakeYT:
        def __init__(self, opts):
            self.opts = self.params = opts

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def extract_info(self, url, download=False, process=False):
            assert self.opts["writeautomaticsub"] and not download and not process
            return info

        def process_ie_result(self, metadata, download=True):
            assert metadata is info and download and self.opts["skip_download"]
            assert self.opts["subtitleslangs"] == ["zh-Hans-en", "en"]
            for lang in self.opts["subtitleslangs"]:
                assert lang in {"en", "zh-Hans-en"}
                (tmp_path / f"source.{lang}.json3").write_text(
                    '{"events":[{"tStartMs":0,"dDurationMs":2000,"segs":[{"utf8":"中文翻译"}]}]}',
                    encoding="utf-8",
                )

    monkeypatch.setattr("app.services.ingestion.public_ytdlp.public_youtube_dl", FakeYT)
    tracks = ytdlp.YtdlpService().download_subtitles(
        "https://www.youtube.com/watch?v=abcdefghijk", tmp_path,
    )["tracks"]
    assert [t["lang"] for t in tracks] == ["zh-Hans-en", "en"]
    selected, lang = await _select_polish_track(tracks)
    assert lang == "zh-Hans-en" and selected["translated"] and selected["source_language"] == "en"
    manifest = _save_all_tracks_as_transcripts(tracks, tmp_path)
    assert manifest[0]["translated"]
    text = (tmp_path / manifest[0]["filename"]).read_text(encoding="utf-8")
    assert "00:00:00,000 --> 00:00:02,000" in text and "中文翻译" in text
    runtime.platform_configs = '{"youtube":{"allow_translated_subtitles":false}}'
    assert [t["lang"] for t in subtitles.youtube_caption_choices(info)] == ["en"]


def test_installed_ytdlp_writes_translated_captions_without_media_or_second_extraction(tmp_path, monkeypatch):
    import json

    from yt_dlp import YoutubeDL

    from app.services.ingestion import subtitles, ytdlp_options
    from app.services.ingestion.youtube_captions import youtube_subtitles
    from app.services.recognition.subtitle_processor import parse_subtitle_file

    runtime = RuntimeSettings(subtitle_languages="zh,en")
    for module in (subtitles, ytdlp_options):
        monkeypatch.setattr(module, "get_runtime_settings", lambda: runtime)
    extractions = []

    def extract(self, url, **kwargs):
        extractions.append((url, kwargs["download"], kwargs["process"]))
        return {
            "id": "abcdefghijk", "title": "Fixture", "webpage_url": url,
            "extractor": "youtube", "extractor_key": "Youtube", "duration": 2,
            "formats": [{"format_id": "18", "ext": "mp4", "url": "https://example.org/fixture.mp4"}],
            "automatic_captions": {"zh-Hans-en": [{
                "ext": "json3", "url": "https://example.org/cc?lang=en&tlang=zh-Hans",
                "data": json.dumps({"events": [
                    {"tStartMs": 0, "dDurationMs": 2000, "segs": [{"utf8": "简体翻译。"}]},
                ]}),
            }]},
        }

    def unexpected_network(*args, **kwargs):
        pytest.fail("inline subtitle data must not start a download")

    monkeypatch.setattr(YoutubeDL, "extract_info", extract)
    monkeypatch.setattr(YoutubeDL, "urlopen", unexpected_network)
    url = "https://www.youtube.com/watch?v=abcdefghijk"
    result = youtube_subtitles(url, tmp_path, ["zh", "en"])
    assert extractions == [(url, False, False)]
    assert result["subtitle_lang"] == "zh-Hans-en"
    track, = result["tracks"]
    assert track["translated"] and track["source_language"] == "en"
    assert parse_subtitle_file(track["path"], track["format"])[0]["text"] == "简体翻译。"
    assert [path.name for path in tmp_path.iterdir()] == ["source.zh-Hans-en.json3"]


def test_youtube_login_is_only_loaded_for_a_youtube_source(monkeypatch, tmp_path):
    from app.services.ingestion import ytdlp_options as opts

    runtime = RuntimeSettings(youtube_cookies_browser="firefox")
    monkeypatch.setattr(opts, "get_runtime_settings", lambda: runtime)
    for url in ("https://example.org/?next=https://youtube.com/", "https://notyoutube.com/",
                "https://youtube.com.example.org/", "https://youtube.com@example.org/"):
        assert opts.ytdlp_auth_opts(url) == {}
    assert opts.ytdlp_auth_opts("https://www.youtube.com/") == {"cookiesfrombrowser": ("firefox",)}
    runtime.youtube_cookies_file = str(tmp_path / "missing")
    assert not opts.ytdlp_auth_opts("https://youtu.be/a")


def test_youtube_cookie_file_is_read_only_and_excludes_other_sites(tmp_path):
    from app.services.ingestion.public_ytdlp import public_youtube_dl

    file = tmp_path / "test.txt"
    contents = (
        "# Netscape HTTP Cookie File\n"
        ".youtube.com\tTRUE\t/\tTRUE\t2147483647\tSAMPLE\tone\n"
        ".other.example\tTRUE\t/\tTRUE\t2147483647\tSAMPLE\ttwo\n"
    )
    file.write_text(contents, encoding="utf8")
    with public_youtube_dl({"cookiefile": str(file), "quiet": True}) as ydl:
        assert [c.domain for c in ydl.cookiejar] == [".youtube.com"]
    assert file.read_text(encoding="utf8") == contents


def test_check_youtube_returns_status_only_even_on_subtitle_rate_limit(monkeypatch):
    from yt_dlp.extractor.youtube import YoutubeIE
    from app.services.ingestion import youtube_captions as yt, ytdlp_options

    runtime = RuntimeSettings(youtube_cookies_browser="firefox")
    monkeypatch.setattr(yt, "get_runtime_settings", lambda: runtime)
    monkeypatch.setattr(ytdlp_options, "get_runtime_settings", lambda: runtime)
    monkeypatch.setattr(YoutubeIE, "is_authenticated", property(lambda self: True))
    calls = []

    class Fake:
        def __init__(self, opts):
            self.params = opts

        def __enter__(self):
            return self

        def __exit__(self, *_):
            return False

        def extract_info(self, url, **kwargs):
            calls.append(url)
            return {"automatic_captions": {"zh-Hans-en": [{"url": "https://example.org/?tlang=zh-Hans&lang=en"}]}}

        def process_ie_result(self, info, download):
            assert self.params["skip_download"] and not self.params["retries"]
            assert self.params["subtitleslangs"] == ["zh-Hans-en"]
            raise RuntimeError("HTTP Error 429: https://example.org/?sensitive=secret")

    monkeypatch.setattr("app.services.ingestion.public_ytdlp.public_youtube_dl", Fake)
    status = yt.check_youtube_access()
    assert status["login"] == "recognized" and status["video"] == "ok"
    assert status["captions"] == "rate_limited" and status["translated"] is True
    assert "secret" not in str(status) and len(calls) == 1


def test_youtube_original_caption_and_explicit_priority(monkeypatch):
    from app.services.ingestion import subtitles

    monkeypatch.setattr(subtitles, "get_runtime_settings", RuntimeSettings)
    info = {
        "subtitles": {"zh-Hant": [{}], "en": [{}]},
        "automatic_captions": {
            "zh-Hans-en": [{"url": "https://example.org/?tlang=zh-Hans"}],
            "zh-orig": [{"url": "https://example.org/?lang=zh"}],
        },
    }
    choices = subtitles.youtube_caption_choices(info, ["zh", "en"])
    assert [item["lang"] for item in choices] == ["zh-Hant", "zh-orig", "en"]
    assert subtitles.youtube_caption_choices(info, ["en", "zh"])[0]["lang"] == "en"
