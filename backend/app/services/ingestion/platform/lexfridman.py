"""Read the official Lex Fridman Podcast transcript without downloading media."""

from __future__ import annotations

import re
from html.parser import HTMLParser
from pathlib import Path
from typing import Any
from urllib.parse import urljoin, urlparse

from app.core.settings import get_runtime_settings
from app.core.source_normalization import lexfridman_slug
from app.services.ingestion.platform.webpage import api as webpage


def _seconds(stamp: str) -> int:
    total = 0
    for part in stamp.split(":"):
        total = total * 60 + int(part)
    return total


class _TranscriptPage(HTMLParser):
    def __init__(self, slug: str):
        super().__init__()
        self.slug = slug
        self.title = ""
        self.meta: dict[str, str] = {}
        self.has_transcript_link = False
        self.blocks: list[str] = []
        self.chapters: list[dict[str, Any]] = []
        self.chapter_times: dict[str, int] = {}
        self.speakers: list[str] = []
        self.segments = 0
        self.segment: dict[str, str] | None = None
        self.field = ""
        self.end_tag = ""
        self.nested = 0
        self.parts: list[str] = []

    def handle_starttag(self, tag, attrs):
        if tag == self.end_tag:
            self.nested += 1
            return
        attr = dict(attrs)
        classes = (attr.get("class") or "").split()
        ident = attr.get("id") or ""
        href = attr.get("href") or ""
        if tag == "meta" and attr.get("property"):
            self.meta[attr["property"]] = attr.get("content") or ""
        if tag == "div" and "ts-segment" in classes:
            self.segment = {}
        if tag == "a" and href:
            if self.field == "ts-timestamp" and re.fullmatch(
                r"https?://(?:www\.)?(?:youtube\.com/watch\?|youtu\.be/)[\w?=&%.-]+", href
            ):
                self.segment["url"] = href
            elif href.startswith("#chapter"):
                self._capture(tag, href)
            elif "-transcript" in href:
                link = urlparse(urljoin("https://lexfridman.com/", href))
                if (
                    link.hostname in {"lexfridman.com", "www.lexfridman.com"}
                    and link.path.rstrip("/") == f"/{self.slug}-transcript"
                ):
                    self.has_transcript_link = True
        elif tag == "h1" and "entry-title" in classes:
            self._capture(tag, "title")
        elif tag == "h2" and ident.startswith("chapter"):
            self._capture(tag, ident)
        elif tag == "span" and self.segment is not None:
            for name in ("ts-name", "ts-timestamp", "ts-text"):
                if name in classes:
                    self._capture(tag, name)
                    break
        elif tag == "br" and self.field:
            self.parts.append(" ")

    def _capture(self, tag: str, field: str):
        self.field, self.end_tag, self.parts = field, tag, []

    def handle_data(self, data):
        if self.field:
            self.parts.append(data)

    def handle_endtag(self, tag):
        if tag == self.end_tag:
            if self.nested:
                self.nested -= 1
                return
            text = " ".join("".join(self.parts).split())
            field = self.field
            self.field = self.end_tag = ""
            if field == "title":
                self.title = text
            elif field.startswith("#chapter"):
                if match := re.match(r"\d+:\d\d(?::\d\d)?", text):
                    self.chapter_times[field[1:]] = _seconds(match.group())
            elif field.startswith("chapter") and text:
                self.blocks.append(f"## {text}")
                self.chapters.append({"title": text, "start_time": self.chapter_times.get(field)})
            elif self.segment is not None:
                self.segment[field] = text
        if tag == "div" and self.segment is not None:
            self._add_segment(self.segment)
            self.segment = None

    def _add_segment(self, segment: dict[str, str]):
        text = segment.get("ts-text")
        if not text:
            return
        speaker = segment.get("ts-name")
        stamp = segment.get("ts-timestamp", "").strip("() ")
        if speaker and speaker not in self.speakers:
            self.speakers.append(speaker)
        if re.fullmatch(r"\d+:\d\d(?::\d\d)?", stamp):
            if self.chapters and self.chapters[-1]["start_time"] is None:
                self.chapters[-1]["start_time"] = _seconds(stamp)
            if link := segment.get("url"):
                stamp = f"[{stamp}]({link})"
        self.blocks.append(
            " ".join(filter(None, (f"**{speaker}**" if speaker else "", stamp, text)))
        )
        self.segments += 1


def _read_page(url: str, slug: str) -> _TranscriptPage:
    html, _ = webpage._get_text_with_retries(
        url,
        headers={"User-Agent": "Mozilla/5.0"},
        timeout=float(get_runtime_settings().web_scrape_timeout_sec or 30),
        label="Lex Fridman Podcast",
    )
    page = _TranscriptPage(slug)
    page.feed(html)
    page.close()
    return page


def fetch_metadata(url: str, output_dir: Path | None = None) -> dict[str, Any]:
    slug = lexfridman_slug(url)
    if not slug:
        raise ValueError("无效的 Lex Fridman 播客链接")
    episode_url = f"https://lexfridman.com/{slug}/"
    transcript_url = f"https://lexfridman.com/{slug}-transcript/"
    episode = None
    if not urlparse(url).path.lower().rstrip("/").endswith("-transcript"):
        episode = _read_page(episode_url, slug)
        if not episode.has_transcript_link:
            if re.match(r"#\d+", episode.title):
                raise RuntimeError("本期 Lex Fridman 播客尚未提供官方逐字稿")
            # Other WordPress posts share the same single-slug URL format.
            return (
                webpage.download_webpage(url, output_dir)
                if output_dir
                else webpage.fetch_metadata(url)
            )

    page = _read_page(transcript_url, slug)
    if not page.segments:
        raise RuntimeError("未能提取 Lex Fridman 官方逐字稿，请检查页面是否包含发言正文")
    title = page.title.removeprefix("Transcript for ") or f"Lex Fridman Podcast – {slug}"
    markdown = "\n\n".join(page.blocks) + "\n"
    meta = episode.meta if episode else page.meta
    extra = {
        "platform": "lexfridman",
        "episode_url": episode_url,
        "transcript_url": transcript_url,
        "speakers": page.speakers,
        "segment_count": page.segments,
    }
    if output_dir:
        output_dir.mkdir(parents=True, exist_ok=True)
        path = output_dir / "source.md"
        path.write_text(markdown, encoding="utf-8")
        extra["source_markdown_path"] = str(path)
    return {
        "id": slug,
        "title": title,
        "webpage_url": transcript_url,
        "original_url": url,
        "platform": "lexfridman",
        "media_type": "podcast",
        "content_subtype": "text_note",
        "uploader": "Lex Fridman",
        "description": markdown,
        "chapters": page.chapters,
        "thumbnail": meta.get("og:image"),
        "upload_date": meta.get("article:published_time", "")[:10].replace("-", ""),
        "extra": extra,
    }
