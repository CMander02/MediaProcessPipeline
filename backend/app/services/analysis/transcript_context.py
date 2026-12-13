"""Use bounded transcript samples and optional public link previews for disambiguation."""

from __future__ import annotations

import re
from html.parser import HTMLParser
from urllib.parse import urlsplit
from urllib.request import Request

from app.core.public_urls import public_urlopen


class _PageHints(HTMLParser):
    def __init__(self):
        super().__init__()
        self.in_title = False
        self.title = ""
        self.description = ""

    def handle_starttag(self, tag, attrs):
        if tag == "title":
            self.in_title = True
        if tag == "meta":
            values = dict(attrs)
            key = str(values.get("name") or values.get("property") or "").lower()
            if key in {"description", "og:description"} and not self.description:
                self.description = (values.get("content") or "").strip()[:240]

    def handle_endtag(self, tag):
        if tag == "title":
            self.in_title = False

    def handle_data(self, data):
        if self.in_title:
            self.title = (self.title + data)[:120]


def reference_urls(description: str) -> list[str]:
    """Read only direct public HTTPS pages. Skip trackers and signed query strings."""
    links = []
    for match in re.finditer(r'https://[^\s<>"，。；、【】]+', description[:12000]):
        url = match.group().rstrip(".,):;）]》")
        try:
            parsed = urlsplit(url)
            if (not parsed.hostname or parsed.username is not None or parsed.query
                    or parsed.port not in {None, 443} or len(url) > 512):
                continue
        except ValueError:
            continue
        url = parsed._replace(fragment="").geturl()
        if url not in links:
            links.append(url)
            if len(links) == 2:
                break
    return links


def page_hint(url: str) -> dict | None:
    request = Request(url, headers={"Accept": "text/html", "Accept-Encoding": "identity"})
    with public_urlopen(request, timeout=4, follow_redirects=False) as response:
        if response.headers.get_content_type() != "text/html":
            return None
        if response.headers.get("Content-Encoding", "identity").lower() != "identity":
            return None
        charset = response.headers.get_content_charset() or "utf-8"
        html = response.read(65536).decode(charset, errors="replace")
    parser = _PageHints()
    parser.feed(html)
    if not parser.title and not parser.description:
        return None
    return {"url": url, "title": parser.title.strip(), "description": parser.description}


def sample_transcript(text: str, limit: int = 2400) -> str:
    if len(text) <= limit:
        return text
    width = (limit - 24) // 5
    starts = [i * (len(text) - width) // 4 for i in range(5)]
    return "\n…\n".join(text[start:start + width] for start in starts)


def topic_hints(analysis: dict) -> dict:
    """Keep guesses separate from canonical entity and speaker fields."""
    result = {}
    gist = analysis.get("gist")
    if isinstance(gist, str) and gist.strip():
        result["gist"] = gist.strip()[:320]
    for key in ("main_topics", "keywords"):
        values = analysis.get(key)
        if isinstance(values, list):
            items = [s.strip()[:80] for s in values if isinstance(s, str) and s.strip()]
            if items:
                result[key] = list(dict.fromkeys(items))[:8]
    return result
