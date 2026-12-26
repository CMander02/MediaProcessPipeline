import pytest

from app.core.archive_index import source_filter, source_key
from app.core.source_resolver import flow_from_metadata, resolve_source_flow
from app.services.ingestion import ytdlp
from app.services.ingestion.platform import lexfridman

EPISODE = "https://lexfridman.com/boris-cherny-katelyn-lesse/"
TRANSCRIPT = EPISODE.rstrip("/") + "-transcript/"
HTML = """
<meta property="article:published_time" content="2026-12-20T12:34:56+00:00">
<h1 class="entry-title">Transcript for A &amp; B | Lex Fridman Podcast #507</h1>
<h2>Table of Contents</h2>
<a href="#chapter0_start">0:00 – Start</a>
<a href="#chapter1_test">1:02:03 – Test</a>
<h2 id="chapter0_start"><span>Start</span></h2>
<div class="ts-segment">
  <span class="ts-name">Lex Fridman</span>
  <span class="ts-timestamp"><a href="https://youtube.com/watch?v=test&#038;t=0">(00:00:00)</a></span>
  <span class="ts-text">Hello <span>there</span> &amp; welcome.</span>
</div>
<h2 id="chapter1_test"><span>Test</span></h2>
<div class="ts-segment">
  <span class="ts-name">Guest</span>
  <span class="ts-timestamp"><a href="javascript:void(0)">(01:02:06)</a></span>
  <span class="ts-text">A second answer.</span>
</div>
<footer>Next episode</footer>
"""


def test_transcript_route_and_identity():
    flow = resolve_source_flow("分享 lexfridman.com/boris-cherny-katelyn-lesse-transcript")
    assert flow.route_type == "lexfridman"
    assert flow.branch == "note"
    assert not flow.requires_uvr and not flow.try_subtitles
    assert [step.id for step in flow.steps] == ["resolve", "download", "analyze", "archive"]
    assert source_key(EPISODE) == source_key(TRANSCRIPT + "?ref=test#chapter1")
    assert resolve_source_flow("https://lexfridman.com/podcast/").platform == "webpage"
    assert resolve_source_flow("https://otherlexfridman.com/guest-transcript").platform == "webpage"
    assert resolve_source_flow("https://lexfridman.com/file.mp3").platform == "direct_media"


@pytest.mark.asyncio
async def test_download_official_transcript(tmp_path, monkeypatch):
    def get_page(url, **kwargs):
        assert url == TRANSCRIPT
        return HTML.replace("A second answer.", "answer " * 1000), "text/html"

    monkeypatch.setattr(lexfridman.webpage, "_get_text_with_retries", get_page)
    result = await ytdlp.download_media(TRANSCRIPT.rstrip("/"), tmp_path)
    assert not result["file_path"] and not result["video_path"]
    metadata = result["metadata"]
    assert source_filter(metadata) == "lexfridman"
    assert metadata["title"] == "A & B | Lex Fridman Podcast #507"
    assert metadata["content_subtype"] == "text_note"
    assert metadata["media_type"] == "podcast"
    assert metadata["upload_date"].startswith("2026-12-20")
    assert metadata["extra"]["speakers"] == ["Lex Fridman", "Guest"]
    assert metadata["extra"]["segment_count"] == 2
    assert metadata["chapters"][1] == {"start_time": 3723, "title": "Test"}
    text = (tmp_path / "source.md").read_text(encoding="utf-8")
    assert text == metadata["description"]
    assert text.startswith(
        "## Start\n\n**Lex Fridman** [00:00:00](https://youtube.com/watch?v=test&t=0)"
    )
    assert "Hello there & welcome." in text
    assert "## Test\n\n**Guest** 01:02:06 " in text
    assert text.count("answer") == 1000
    assert not any(s in text for s in ("Table of Contents", "Next episode", "javascript:"))


@pytest.mark.asyncio
async def test_episode_follows_only_matching_transcript(monkeypatch):
    pages = {
        EPISODE: '<a href="/unrelated-transcript/">Other</a>'
        '<a href="/boris-cherny-katelyn-lesse-transcript">Transcript</a>',
        TRANSCRIPT: HTML,
    }
    monkeypatch.setattr(
        lexfridman.webpage, "_get_text_with_retries", lambda url, **kw: (pages[url], "")
    )
    metadata = await ytdlp.fetch_metadata(EPISODE)
    assert metadata.source_url == TRANSCRIPT
    flow = flow_from_metadata(resolve_source_flow(EPISODE), metadata)
    assert flow.flow_id == "lexfridman_transcript"


def test_unavailable_transcript_is_not_saved_as_a_note(monkeypatch, tmp_path):
    html = '<h1 class="entry-title">#507 – Test</h1><a href="/another-transcript/">Next</a>'
    monkeypatch.setattr(lexfridman.webpage, "_get_text_with_retries", lambda *a, **kw: (html, ""))
    for url in (EPISODE, TRANSCRIPT):
        with pytest.raises(RuntimeError, match="逐字稿"):
            lexfridman.fetch_metadata(url, tmp_path)
    assert not (tmp_path / "source.md").exists()
