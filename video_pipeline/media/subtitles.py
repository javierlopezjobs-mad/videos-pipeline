"""Subtitle formatting helpers shared by transcription and subtitle stages."""

from __future__ import annotations

import textwrap
from collections.abc import Mapping, Sequence
from typing import Any

TimestampSegment = Mapping[str, Any]


def _timestamp(seconds: float, separator: str) -> str:
    milliseconds = max(0, round(float(seconds) * 1000))
    hours, remainder = divmod(milliseconds, 3_600_000)
    minutes, remainder = divmod(remainder, 60_000)
    secs, millis = divmod(remainder, 1000)
    return f"{hours:02d}:{minutes:02d}:{secs:02d}{separator}{millis:03d}"


def srt_timestamp(seconds: float) -> str:
    return _timestamp(seconds, ",")


def vtt_timestamp(seconds: float) -> str:
    return _timestamp(seconds, ".")


def wrap_text(text: str, max_line_chars: int) -> str:
    normalized = " ".join(text.split())
    if not normalized:
        return ""
    if max_line_chars < 1:
        return normalized
    return "\n".join(textwrap.wrap(normalized, width=max_line_chars, break_long_words=False))


def _text(segment: TimestampSegment, max_line_chars: int | None = None) -> str:
    text = str(segment.get("text", "")).strip()
    if max_line_chars is None:
        return text
    return wrap_text(text, max_line_chars)


def segments_to_srt(segments: Sequence[TimestampSegment], max_line_chars: int | None = None) -> str:
    blocks: list[str] = []
    for index, segment in enumerate(segments, start=1):
        start = srt_timestamp(float(segment["start"]))
        end = srt_timestamp(float(segment["end"]))
        blocks.append(f"{index}\n{start} --> {end}\n{_text(segment, max_line_chars)}\n")
    return "\n".join(blocks)


def segments_to_vtt(segments: Sequence[TimestampSegment], max_line_chars: int | None = None) -> str:
    blocks: list[str] = ["WEBVTT", ""]
    for segment in segments:
        start = vtt_timestamp(float(segment["start"]))
        end = vtt_timestamp(float(segment["end"]))
        blocks.append(f"{start} --> {end}\n{_text(segment, max_line_chars)}\n")
    return "\n".join(blocks)
