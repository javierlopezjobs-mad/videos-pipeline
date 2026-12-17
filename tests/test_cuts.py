from __future__ import annotations

from typing import Any

import pytest

from video_pipeline.media.cuts import (
    build_plan,
    filler_intervals,
    keep_ranges,
    parse_silencedetect,
    validate_plan,
)


def test_parse_silencedetect() -> None:
    output = """
[silencedetect @ 0x1] silence_start: 1.500
[silencedetect @ 0x1] silence_end: 2.750 | silence_duration: 1.250
[silencedetect @ 0x1] silence_start: 8.000
"""
    assert parse_silencedetect(output) == [(1.5, 2.75)]


def test_build_plan_applies_padding_and_keeps_full_coverage() -> None:
    plan = build_plan(10.0, [(3.0, 5.0)], padding=0.5, min_keep=0.4)
    assert plan["segments"] == [
        {"action": "keep", "start": 0.0, "end": 3.5, "reason": "speech"},
        {"action": "remove", "start": 3.5, "end": 4.5, "reason": "silence"},
        {"action": "keep", "start": 4.5, "end": 10.0, "reason": "speech"},
    ]
    assert keep_ranges(plan) == [(0.0, 3.5), (4.5, 10.0)]
    validate_plan(plan, 10.0)


def test_build_plan_merges_filler_with_overlapping_silence() -> None:
    plan = build_plan(
        10.0,
        [(3.0, 5.0)],
        [(3.2, 3.4)],
        padding=0.2,
        min_keep=0.4,
        filler_padding=0.1,
    )
    remove = [item for item in plan["segments"] if item["action"] == "remove"]
    assert remove == [{"action": "remove", "start": 3.1, "end": 4.8, "reason": "filler+silence"}]
    assert plan["filler_count"] == 1


def test_build_plan_trims_tail_after_last_speech() -> None:
    plan = build_plan(
        10.0,
        [],
        padding=0.0,
        min_keep=0.4,
        tail_start=7.3,
    )
    assert plan["tail_start"] == 7.3
    assert plan["segments"][-1] == {
        "action": "remove",
        "start": 7.3,
        "end": 10.0,
        "reason": "tail",
    }
    assert keep_ranges(plan) == [(0.0, 7.3)]


def test_build_plan_absorbs_tiny_keeps() -> None:
    plan = build_plan(10.0, [(2.0, 3.0), (3.2, 4.0)], padding=0.1, min_keep=0.5)
    assert plan["segments"] == [
        {"action": "keep", "start": 0.0, "end": 2.1, "reason": "speech"},
        {"action": "remove", "start": 2.1, "end": 3.9, "reason": "silence"},
        {"action": "keep", "start": 3.9, "end": 10.0, "reason": "speech"},
    ]


@pytest.mark.parametrize(
    "segments",
    [
        [
            {"action": "keep", "start": 0.0, "end": 1.0},
            {"action": "keep", "start": 2.0, "end": 3.0},
        ],
        [
            {"action": "keep", "start": 0.0, "end": 1.0},
            {"action": "remove", "start": 1.0, "end": 1.0},
        ],
        [{"action": "skip", "start": 0.0, "end": 1.0}],
    ],
)
def test_validate_plan_rejects_invalid_edits(segments: list[dict[str, Any]]) -> None:
    with pytest.raises(ValueError):
        validate_plan({"segments": segments}, 3.0)


def test_filler_intervals_prefers_word_timestamps() -> None:
    transcript = {
        "segments": [
            {
                "start": 0.0,
                "end": 5.0,
                "text": "um hola",
                "words": [
                    {"word": "um", "start": 1.0, "end": 1.3},
                    {"word": "hola", "start": 1.5, "end": 2.0},
                ],
            }
        ]
    }
    assert filler_intervals(transcript, [r"\bum\b"], 0.1) == [(0.9, 1.4)]


def test_filler_intervals_falls_back_to_segment_timing() -> None:
    transcript = {"segments": [{"start": 1.0, "end": 2.0, "text": " eh "}]}
    assert filler_intervals(transcript, [r"\beh\b"], 0.2) == [(0.8, 2.2)]
