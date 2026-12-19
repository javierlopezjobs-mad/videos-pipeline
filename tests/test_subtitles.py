from __future__ import annotations

from video_pipeline.media.subtitles import (
    segments_to_srt,
    segments_to_vtt,
    srt_timestamp,
    vtt_timestamp,
)

SEGMENTS = [
    {"start": 0.0, "end": 1.25, "text": "Hola mundo"},
    {"start": 61.2, "end": 62.5, "text": "Segunda línea"},
]


def test_timestamp_formats() -> None:
    assert srt_timestamp(0) == "00:00:00,000"
    assert srt_timestamp(1.9996) == "00:00:02,000"
    assert srt_timestamp(61.234) == "00:01:01,234"
    assert srt_timestamp(3661.007) == "01:01:01,007"
    assert vtt_timestamp(61.234) == "00:01:01.234"


def test_segments_to_srt() -> None:
    srt = segments_to_srt(SEGMENTS)
    assert srt.startswith("1\n00:00:00,000 --> 00:00:01,250\nHola mundo\n\n")
    assert "2\n00:01:01,200 --> 00:01:02,500\nSegunda línea\n" in srt


def test_segments_to_vtt() -> None:
    vtt = segments_to_vtt(SEGMENTS)
    assert vtt.startswith("WEBVTT\n\n00:00:00.000 --> 00:00:01.250\nHola mundo\n\n")
    assert "00:01:01.200 --> 00:01:02.500\nSegunda línea\n" in vtt


def test_empty_segments_still_produce_valid_vtt() -> None:
    assert segments_to_srt([]) == ""
    assert segments_to_vtt([]) == "WEBVTT\n"


def test_segments_wrap_text() -> None:
    segments = [{"start": 0.0, "end": 1.0, "text": "uno dos tres cuatro cinco"}]
    srt = segments_to_srt(segments, max_line_chars=10)
    assert "uno dos\n" in srt
    assert "tres\n" in srt
    assert "cuatro\ncinco\n" in srt
