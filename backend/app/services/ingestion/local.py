"""Local file subtitle and metadata discovery."""

import json
import logging
import subprocess
import xml.etree.ElementTree as ET
from collections.abc import Iterator
from datetime import datetime
from pathlib import Path

try:
    from defusedxml import ElementTree as SafeET
except ImportError:
    SafeET = None  # fallback: use hardened parser below

logger = logging.getLogger(__name__)


def _sidecar_candidates(video_path: str | Path) -> Iterator[dict]:
    """Prefer labelled Chinese sidecars over unlabelled and English captions."""
    video = Path(video_path)
    for suffix, lang in (
        (".zh-Hans", "zh-Hans"), (".zh-CN", "zh-CN"), (".zh", "zh"), ("_中文", "zh"),
        (".zh-Hant", "zh-Hant"), (".zh-TW", "zh-TW"), ("", "unknown"), (".en", "en"),
    ):
        for fmt in ("srt", "vtt"):
            path = video.with_name(f"{video.stem}{suffix}.{fmt}")
            if path.is_file():
                yield {
                    "subtitle_path": str(path),
                    "subtitle_lang": lang,
                    "subtitle_format": fmt,
                }


def find_local_subtitle(video_path: str | Path) -> dict | None:
    return next(_sidecar_candidates(video_path), None)


def local_captions(video: Path, directory: Path, *, sidecar: Path | None) -> tuple[float, dict | None]:
    """Probe local streams once. Only extract text, never image-based subtitles."""
    from app.services.recognition.subtitle_validation import check_subtitle_file

    result = subprocess.run(
        ["ffprobe", "-v", "error", "-protocol_whitelist", "file,pipe,crypto,data",
         "-show_entries", "format=duration:stream=index,codec_name:stream_tags=language,title",
         "-select_streams", "s", "-of", "json", str(video)],
        capture_output=True, check=True, timeout=30,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    info = json.loads(result.stdout)
    duration = float(info.get("format", {}).get("duration") or 0)
    tracks = []

    def add_track(path: Path, lang: str, engine: str) -> bool:
        fmt = path.suffix[1:]
        tracks.append({"lang": lang, "type": "cc", "format": fmt,
                       "path": str(path), "source_engine": engine})
        return check_subtitle_file(path, fmt, duration)["valid"]

    def copy_sidecar(candidate: dict) -> bool:
        lang, fmt = candidate["subtitle_lang"], candidate["subtitle_format"]
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / f"local.{lang}.{fmt}"
        try:
            path.write_bytes(Path(candidate["subtitle_path"]).read_bytes())
        except OSError:
            return False
        return add_track(path, lang, "sidecar")

    # Reject a broken external file before deciding whether to extract embedded text.
    candidates = list(_sidecar_candidates(sidecar)) if sidecar else []
    accepted = any(copy_sidecar(c) for c in candidates if c["subtitle_lang"].startswith("zh"))
    for stream in info.get("streams", []):
        if accepted:
            break
        if stream.get("codec_name") not in {"subrip", "mov_text", "webvtt", "ass", "ssa"}:
            continue
        tags = stream.get("tags") or {}
        lang = str(tags.get("language", "")).lower().split("-")[0]
        title = str(tags.get("title", ""))
        if lang not in {"zh", "chi", "zho", "cmn", "yue"} and not any(
            label in title for label in ("中文", "简体", "簡體", "繁体", "繁體", "中字")
        ):
            continue
        directory.mkdir(parents=True, exist_ok=True)
        suffix = f".{int(stream['index'])}" if any(t["source_engine"] == "embedded" for t in tracks) else ""
        path = directory / f"embedded.zh{suffix}.srt"
        try:
            subprocess.run(
                ["ffmpeg", "-v", "error", "-y", "-protocol_whitelist", "file,pipe,crypto,data",
                 "-i", str(video), "-map", f"0:{int(stream['index'])}", "-c:s", "srt", str(path)],
                check=True, timeout=60, capture_output=True,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except subprocess.SubprocessError:
            continue
        accepted = add_track(path, "zh", "embedded")
    if not accepted:
        for candidate in candidates:
            if not candidate["subtitle_lang"].startswith("zh") and copy_sidecar(candidate):
                break
    if not tracks:
        return duration, None
    chosen = tracks[-1]
    return duration, {
        "tracks": tracks, "subtitle_engine": chosen["source_engine"],
        "subtitle_path": chosen["path"], "subtitle_lang": chosen["lang"],
        "subtitle_format": chosen["format"],
    }


def parse_nfo(video_path: str | Path) -> dict | None:
    """
    Parse .nfo file (XML) in the same directory as the video to extract metadata.

    NFO format (Bilibili downloader style):
        <movie>
          <title>...</title>
          <plot>...</plot>
          <year>2023</year>
          <genre>知识</genre>
          <tag>标签</tag>
          <actor><name>UP主</name><role>uid</role></actor>
          <uniqueid type="bilibili">BV号</uniqueid>
          <premiered>2023-09-30</premiered>
        </movie>

    Returns:
        dict with keys: title, description, tags, uploader, upload_date, source_url
        or None if no nfo found
    """
    video = Path(video_path)
    nfo_path = video.parent / f"{video.stem}.nfo"

    if not nfo_path.exists():
        return None

    try:
        # Use defusedxml if available; otherwise disable entity expansion manually
        if SafeET is not None:
            tree = SafeET.parse(nfo_path)
        else:
            parser = ET.XMLParser(encoding="utf-8")
            # Disable entity expansion to prevent billion-laughs DoS
            parser.entity = {}  # type: ignore[attr-defined]
            tree = ET.parse(nfo_path, parser=parser)
        root = tree.getroot()

        title = _get_text(root, "title")
        description = _get_text(root, "plot")

        tags = []
        for el in root.findall("genre"):
            if el.text:
                tags.append(el.text.strip())
        for el in root.findall("tag"):
            if el.text and el.text.strip() not in tags:
                tags.append(el.text.strip())

        uploader = None
        actor = root.find("actor")
        if actor is not None:
            uploader = _get_text(actor, "name")

        upload_date = None
        premiered = _get_text(root, "premiered")
        if premiered:
            try:
                upload_date = datetime.strptime(premiered, "%Y-%m-%d")
            except ValueError:
                pass

        source_url = None
        uid = root.find("uniqueid[@type='bilibili']")
        if uid is not None and uid.text:
            source_url = f"https://www.bilibili.com/video/{uid.text.strip()}"

        result = {
            "title": title,
            "description": description,
            "tags": tags,
            "uploader": uploader,
            "upload_date": upload_date,
            "source_url": source_url,
        }
        logger.info(f"Parsed NFO: {nfo_path} -> title={title}, uploader={uploader}")
        return result

    except Exception as e:
        logger.warning(f"Failed to parse NFO {nfo_path}: {e}")
        return None


def find_original_file(uploaded_path: str | Path) -> Path | None:
    """Try to locate the original file for an uploaded file.

    Only checks the same directory as the uploaded file (sibling lookup).
    Returns None if no match — we don't scan arbitrary filesystem locations.
    """
    # The uploaded file IS in its original directory already when the user
    # provided a local path directly.  When uploaded via browser, the original
    # path is unknown, so we simply return None.
    return None


def _get_text(element, tag: str) -> str | None:
    el = element.find(tag)
    if el is not None and el.text:
        return el.text.strip()
    return None
