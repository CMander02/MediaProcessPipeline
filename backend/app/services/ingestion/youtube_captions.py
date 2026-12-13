"""Fetch selected YouTube subtitles with one extraction and one read-only session."""

from __future__ import annotations

from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from app.core.settings import get_runtime_settings
from app.services.ingestion.subtitles import _empty_subtitle_result, youtube_caption_choices
from app.services.ingestion.ytdlp_options import (
    _YtdlpLogger,
    _youtube_network_error,
    is_youtube_network_error,
    raise_youtube_access_error,
    ytdlp_auth_opts,
    ytdlp_base_opts,
)

_CHECK_VIDEO = "https://www.youtube.com/watch?v=jNQXAC9IVRw"


def _failure(error: Exception | str) -> str:
    text = str(error).lower().replace("’", "'")
    if "429" in text or "too many requests" in text:
        return "rate_limited"
    if "confirm you're not a bot" in text or "sign in" in text:
        return "verification"
    if is_youtube_network_error(error):
        return "unreachable"
    if "403" in text or "forbidden" in text:
        return "forbidden"
    return "failed"


def _diagnostic(reason: str) -> dict:
    # Never include a signed caption URL, local path or extractor error in task metadata.
    detail = {
        "rate_limited": "YouTube 字幕接口限流（HTTP 429），已停止重试。",
        "unreachable": "无法连接 YouTube 字幕接口。",
        "forbidden": "YouTube 拒绝了字幕请求（HTTP 403）。",
        "empty": "视频没有符合语言偏好的字幕。",
    }.get(reason, "未能读取 YouTube 字幕。")
    return {
        "stage": "subtitle", "status": "failed", "reason": reason,
        "detail": detail, "fallback": "media_download_asr",
    }


def youtube_subtitles(
    url: str, output_dir: Path, langs: list[str] | None, *, check: dict | None = None,
) -> dict[str, Any]:
    from app.services.ingestion.public_ytdlp import public_youtube_dl

    logger = _YtdlpLogger()
    opts = {
        **ytdlp_base_opts(logger),
        **ytdlp_auth_opts(url),
        "quiet": True, "skip_download": True, "noplaylist": True,
        # This also asks YouTube for translations of manual captions, without
        # printing every translation to stdout as listsubtitles does.
        "writeautomaticsub": True, "writesubtitles": True,
        "subtitlesformat": "json3/vtt/srt", "outtmpl": str(output_dir / "source.%(ext)s"),
        "ignoreerrors": False,
    }
    if check is not None:
        opts.update(socket_timeout=10, retries=0, extractor_retries=0, cachedir=False, remote_components=[])
    choices = []
    failure = "empty"
    stage = "login" if check is not None else "video"
    try:
        with public_youtube_dl(opts) as ydl:
            if check is not None:
                from yt_dlp.extractor.youtube import YoutubeIE

                if check["login"] != "anonymous":
                    check["login"] = "recognized" if YoutubeIE(ydl).is_authenticated else "missing"
            stage = "video"
            info = ydl.extract_info(url, download=False, process=False)
            if not info or info.get("_type", "video") != "video":
                raise ValueError("Expected a single YouTube video")
            if check is not None:
                check["video"] = "ok"
            stage = "captions"
            choices = youtube_caption_choices(info, langs)
            if check is not None:
                choices = choices[:1]
                if choices:
                    check.update(language=choices[0]["lang"], translated=choices[0]["translated"])
            if choices:
                # Process the same extractor result. Reopening the video for every
                # language loses the session and needlessly increases request volume.
                ydl.params["subtitleslangs"] = list(dict.fromkeys(c["lang"] for c in choices))
                ydl.process_ie_result(info, download=True)
                failure = "failed"
            if logger.has_youtube_network_error(url):
                failure = _failure(logger.network_error_summary())
    except Exception as exc:
        failure = _failure(exc)
        if check is not None:
            check[stage] = "unreadable" if stage == "login" else failure
            return _empty_subtitle_result(engine="yt-dlp")
        raise_youtube_access_error(exc, url)
        if stage == "video" and is_youtube_network_error(exc, url):
            raise _youtube_network_error(url, exc) from exc

    tracks = []
    seen: set[str] = set()
    for choice in choices:
        lang = choice["lang"]
        if lang in seen:
            continue
        seen.add(lang)
        for fmt in ("json3", "vtt", "srt"):
            path = output_dir / f"source.{lang}.{fmt}"
            if path.is_file() and path.stat().st_size:
                tracks.append({**choice, "path": str(path), "format": fmt, "source_engine": "yt-dlp"})
                break
    if check is not None:
        check["captions"] = "ok" if tracks else failure
    if not tracks:
        return _empty_subtitle_result(engine="yt-dlp", diagnostics=[_diagnostic(failure)])
    first = tracks[0]
    return {
        "tracks": tracks, "subtitle_path": first["path"], "subtitle_lang": first["lang"],
        "subtitle_format": first["format"], "subtitle_engine": "yt-dlp",
        "diagnostics": [_diagnostic(failure)] if failure == "rate_limited" else [],
    }


def check_youtube_access() -> dict[str, Any]:
    """Check the configured worker with a fixed public video. Never accept a URL or secrets."""
    from yt_dlp.version import __version__

    rt = get_runtime_settings()
    cookie_file = rt.youtube_cookies_file.strip()
    status = {
        "version": __version__,
        "login": "unreadable" if cookie_file or rt.youtube_cookies_browser else "anonymous",
        "video": "not_checked", "captions": "not_checked",
    }
    if cookie_file and not Path(cookie_file).is_file():
        return {**status, "login": "file_missing"}
    with TemporaryDirectory(prefix="mpp-youtube-") as temp:
        result = youtube_subtitles(_CHECK_VIDEO, Path(temp), ["zh", "en"], check=status)
        if status["captions"] == "ok":
            from app.services.recognition.subtitle_processor import parse_subtitle_file

            try:
                if not parse_subtitle_file(result["subtitle_path"], result["subtitle_format"]):
                    status["captions"] = "empty"
            except (OSError, ValueError, KeyError, TypeError):
                status["captions"] = "failed"
    return status
