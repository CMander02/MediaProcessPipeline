"""Propose labels from the recording without regenerating or aligning any text."""

from __future__ import annotations

from collections import Counter, defaultdict

from app.services.analysis.speaker_cli_profile import cue_interval, transcript_cues
from app.services.analysis.transcript_outputs import UNKNOWN_SPEAKER, _split_speaker_prefix


def _match_labels(segments: list[dict], existing: dict[int, str | None]) -> dict[str, str]:
    """Reuse a label only when both the voice and that label agree on a clear majority."""
    votes = defaultdict(Counter)
    durations = defaultdict(Counter)
    labels = Counter()
    used = set(existing.values())
    for row in segments:
        voice = row["speaker"]
        label = existing[row["index"]]
        counts = votes[voice]  # Include voices with no previous labels.
        if not label or label.casefold() == UNKNOWN_SPEAKER:
            continue
        duration = row["end"] - row["start"]
        counts[label] += 1
        durations[voice][label] += duration
        labels[label] += duration
    mapping = {}
    number = 1
    for voice, counts in votes.items():
        evidence = durations[voice]
        if evidence:
            label, weight = evidence.most_common(1)[0]
            if (counts[label] >= 2 and weight * 3 > 2 * evidence.total()
                    and weight * 3 > 2 * labels[label]):
                mapping[voice] = label
                continue
        while f"声音 {number}" in used:
            number += 1
        mapping[voice] = f"声音 {number}"
        number += 1
    return mapping


def _reviewable(segments: list[dict]) -> list[dict]:
    # Parallel subtitles can share the same detected voice when an interjection
    # went undetected. Neither cue is reliable evidence for reassigning a name.
    overlapping = set()
    latest = None
    for row in sorted(segments, key=lambda item: item["start"]):
        if latest is not None and row["start"] < latest["end"]:
            overlapping.update((latest["index"], row["index"]))
        if latest is None or row["end"] > latest["end"]:
            latest = row

    clear = []
    for row in segments:
        speaker = row.get("speaker")
        if row["index"] in overlapping or not speaker or speaker.casefold() == UNKNOWN_SPEAKER:
            continue
        duration = row["end"] - row["start"]
        evidence = row.get("speaker_assignment") or {}
        # A short acknowledgment or a voice touching just the edge of the cue
        # is insufficient to challenge an existing attribution.
        if evidence.get("status") != "mixed" and evidence.get("seconds", duration) >= max(0.5, duration / 2):
            clear.append(row)
    return clear


def review_audio(value: dict, num_speakers: int | None) -> tuple[list[dict], dict]:
    from app.core.queue import _release_local_llm_runtime
    from app.services.recognition.diarization import get_diarization_service

    cues = transcript_cues(value["srt"])
    by_index = {cue["index"]: cue for cue in cues}
    if len(by_index) != len(cues):
        raise ValueError("字幕编号重复，请先整理字幕")
    segments = []
    existing = {}
    for index, cue in by_index.items():
        bounds = cue_interval(cue["timestamp"])
        if not bounds:
            continue
        existing[index] = _split_speaker_prefix(cue["text"])[0] if value["input_labeled"] else None
        segments.append({"index": index, "start": bounds[0], "end": bounds[1]})
    if not segments:
        raise ValueError("字幕缺少有效时间码，无法匹配声音")
    _release_local_llm_runtime()
    result = get_diarization_service().apply(
        value["media"], segments, num_speakers=num_speakers, cache_path=None,
    )
    clear = _reviewable(result["segments"])
    mapping = _match_labels(clear, existing)
    candidates = []
    for row in clear:
        index = row["index"]
        old = existing[index]
        label = mapping[row["speaker"]]
        if label != old:
            cue = by_index[index]
            candidates.append({
                "index": index, "timestamp": cue["timestamp"], "old_speaker": old,
                "proposed_speaker": label, "text": cue["text"],
            })
    return candidates, {
        "source": "audio", "speaker_count": result["speaker_count"],
        "requested_count": num_speakers, "unassigned": len(cues) - len(clear),
    }
