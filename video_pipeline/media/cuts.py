"""Pure helpers for building and applying reviewable cut plans."""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from typing import Any

Interval = tuple[float, float]
Removal = tuple[float, float, str]

_START_RE = re.compile(r"silence_start:\s*(-?[\d.]+)")
_END_RE = re.compile(r"silence_end:\s*(-?[\d.]+)")


def parse_silencedetect(output: str) -> list[Interval]:
    intervals: list[Interval] = []
    start: float | None = None
    for line in output.splitlines():
        start_match = _START_RE.search(line)
        if start_match is not None:
            start = float(start_match.group(1))
            continue
        end_match = _END_RE.search(line)
        if end_match is not None and start is not None:
            intervals.append((start, float(end_match.group(1))))
            start = None
    return intervals


def _merge_removals(items: Sequence[Removal]) -> list[Removal]:
    cleaned = [(start, end, reason) for start, end, reason in items if end > start]
    if not cleaned:
        return []
    cleaned.sort(key=lambda item: (item[0], item[1]))
    merged: list[list[Any]] = [list(cleaned[0])]
    for start, end, reason in cleaned[1:]:
        current = merged[-1]
        if start <= float(current[1]) + 1e-6:
            current[1] = max(float(current[1]), end)
            reasons = str(current[2]).split("+")
            if reason not in reasons:
                reasons.append(reason)
                current[2] = "+".join(reasons)
        else:
            merged.append([start, end, reason])
    return [(float(start), float(end), str(reason)) for start, end, reason in merged]


def _complement(intervals: Sequence[Any], duration: float) -> list[Interval]:
    result: list[Interval] = []
    cursor = 0.0
    for raw_start, raw_end, *_ in intervals:
        start = max(0.0, min(float(raw_start), duration))
        end = max(0.0, min(float(raw_end), duration))
        if start > cursor:
            result.append((cursor, start))
        cursor = max(cursor, end)
    if cursor < duration:
        result.append((cursor, duration))
    return [(start, end) for start, end in result if end - start > 1e-6]


def _reason_for(start: float, end: float, removals: Sequence[Removal]) -> str:
    reasons: list[str] = []
    for removal_start, removal_end, reason in removals:
        if removal_start < end and removal_end > start and reason not in reasons:
            reasons.append(reason)
    return "+".join(reasons) or "silence"


def build_plan(
    duration: float,
    silences: Sequence[Interval],
    fillers: Sequence[Interval] = (),
    *,
    padding: float = 0.15,
    min_keep: float = 0.4,
    filler_padding: float = 0.05,
    tail_start: float | None = None,
) -> dict[str, Any]:
    removals: list[Removal] = []
    for start, end in silences:
        trimmed = (max(0.0, start + padding), min(duration, end - padding))
        if trimmed[1] > trimmed[0]:
            removals.append((*trimmed, "silence"))
    for start, end in fillers:
        expanded = (max(0.0, start - filler_padding), min(duration, end + filler_padding))
        if expanded[1] > expanded[0]:
            removals.append((*expanded, "filler"))
    if tail_start is not None:
        clipped = max(0.0, min(tail_start, duration))
        if clipped < duration:
            removals.append((clipped, duration, "tail"))

    merged = _merge_removals(removals)
    keeps = [item for item in _complement(merged, duration) if item[1] - item[0] >= min_keep]
    final_removals = _merge_removals(
        [(*item, _reason_for(*item, merged)) for item in _complement(keeps, duration)]
    )

    segments: list[dict[str, Any]] = []
    cursor = 0.0
    for start, end in keeps:
        if start > cursor:
            segments.append(
                {
                    "action": "remove",
                    "start": round(cursor, 3),
                    "end": round(start, 3),
                    "reason": _reason_for(cursor, start, final_removals),
                }
            )
        segments.append(
            {
                "action": "keep",
                "start": round(start, 3),
                "end": round(end, 3),
                "reason": "speech",
            }
        )
        cursor = end
    if cursor < duration:
        segments.append(
            {
                "action": "remove",
                "start": round(cursor, 3),
                "end": round(duration, 3),
                "reason": _reason_for(cursor, duration, final_removals),
            }
        )

    return {
        "version": 1,
        "duration": round(duration, 3),
        "padding": padding,
        "min_keep": min_keep,
        "filler_padding": filler_padding,
        "silence_count": len(silences),
        "filler_count": len(fillers),
        "tail_start": round(tail_start, 3) if tail_start is not None else None,
        "segments": segments,
    }


def validate_plan(plan: Mapping[str, Any], duration: float | None = None) -> None:
    segments = plan.get("segments")
    if not isinstance(segments, list) or not segments:
        raise ValueError("cuts.json must contain a non-empty 'segments' list")
    cursor = 0.0
    for index, segment in enumerate(segments):
        if not isinstance(segment, Mapping):
            raise ValueError(f"segment {index} must be an object")
        if segment.get("action") not in ("keep", "remove"):
            raise ValueError(f"segment {index} action must be 'keep' or 'remove'")
        try:
            start = float(segment["start"])
            end = float(segment["end"])
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError(f"segment {index} has invalid start/end") from exc
        if end <= start:
            raise ValueError(f"segment {index} end must be greater than start")
        if abs(start - cursor) > 0.02:
            raise ValueError(f"segment {index} is not contiguous")
        cursor = end
    if duration is not None and abs(cursor - float(duration)) > 0.05:
        raise ValueError("segments must cover the source duration")


def keep_ranges(plan: Mapping[str, Any]) -> list[Interval]:
    return [
        (float(segment["start"]), float(segment["end"]))
        for segment in plan.get("segments", [])
        if segment.get("action") == "keep"
    ]


def filler_intervals(
    transcript: Mapping[str, Any], patterns: Sequence[str], padding: float
) -> list[Interval]:
    if not patterns:
        return []
    compiled = [re.compile(pattern, re.IGNORECASE) for pattern in patterns]
    intervals: list[Interval] = []
    for segment in transcript.get("segments", []):
        words = segment.get("words") or []
        matched = [
            word
            for word in words
            if any(rule.search(str(word.get("word", ""))) for rule in compiled)
        ]
        if matched:
            for word in matched:
                interval = (
                    round(float(word.get("start", 0.0)) - padding, 3),
                    round(float(word.get("end", 0.0)) + padding, 3),
                )
                intervals.append((max(0.0, interval[0]), interval[1]))
        elif any(rule.search(str(segment.get("text", ""))) for rule in compiled):
            interval = (
                round(float(segment.get("start", 0.0)) - padding, 3),
                round(float(segment.get("end", 0.0)) + padding, 3),
            )
            intervals.append((max(0.0, interval[0]), interval[1]))
    return intervals
