"""Pure helpers for mapping transcript timing into cut timelines."""

from __future__ import annotations

import wave
from collections.abc import Mapping, Sequence
from pathlib import Path

Interval = tuple[float, float]


def _as_float(value: object) -> float:
    if isinstance(value, (int, float, str)):
        return float(value)
    raise ValueError("expected a numeric value")


def retime_segments(
    segments: Sequence[Mapping[str, object]], keep_ranges: Sequence[Interval]
) -> list[dict[str, object]]:
    timeline: list[tuple[float, float, float]] = []
    offset = 0.0
    for start, end in keep_ranges:
        timeline.append((offset, offset + (end - start), start))
        offset += end - start

    result: list[dict[str, object]] = []
    for segment in segments:
        try:
            source_start = _as_float(segment["start"])
            source_end = _as_float(segment["end"])
        except (KeyError, TypeError, ValueError):
            continue
        if source_end <= source_start:
            continue
        overlaps: list[Interval] = []
        for output_start, output_end, source_offset in timeline:
            overlap_start = max(source_start, source_offset)
            overlap_end = min(source_end, source_offset + (output_end - output_start))
            if overlap_end <= overlap_start:
                continue
            mapped_start = output_start + (overlap_start - source_offset)
            mapped_end = output_start + (overlap_end - source_offset)
            overlaps.append((mapped_start, mapped_end))
        if not overlaps:
            continue
        start = min(item[0] for item in overlaps)
        end = max(item[1] for item in overlaps)
        result.append(
            {
                "source_start": round(source_start, 3),
                "source_end": round(source_end, 3),
                "start": round(start, 3),
                "end": round(end, 3),
                "duration": round(end - start, 3),
                "text": str(segment.get("text", "")).strip(),
            }
        )
    return result


def fit_tempo(raw_duration: float, slot_duration: float, max_shift: float) -> float:
    if raw_duration <= 0 or slot_duration <= 0:
        return 1.0
    ratio = raw_duration / slot_duration
    lower = 1.0 / (1.0 + max_shift)
    upper = 1.0 + max_shift
    return round(min(upper, max(lower, ratio)), 4)


def drift_metrics(
    raw_duration: float, slot_duration: float, tempo: float, tolerance: float
) -> dict[str, object]:
    drift = raw_duration - slot_duration
    relative = abs(drift) / slot_duration if slot_duration > 0 else 0.0
    adjusted = raw_duration / tempo if tempo > 0 else raw_duration
    return {
        "raw_duration": round(raw_duration, 3),
        "slot_duration": round(slot_duration, 3),
        "drift": round(drift, 3),
        "relative_drift": round(relative, 4),
        "tempo": round(tempo, 4),
        "residual": round(adjusted - slot_duration, 3),
        "needs_review": relative > tolerance,
    }


def wav_duration(path: Path) -> float:
    with wave.open(str(path), "rb") as handle:
        return handle.getnframes() / handle.getframerate()


def mix_command(
    paths: Sequence[Path], starts: Sequence[float], total: float, output: Path
) -> list[str]:
    args: list[str] = []
    for path in paths:
        args.extend(["-i", str(path)])
    filters: list[str] = []
    for index, start in enumerate(starts):
        delay_ms = round(max(0.0, start) * 1000)
        filters.append(f"[{index}:a]adelay={delay_ms}:all=1[a{index}]")
    labels = "".join(f"[a{index}]" for index in range(len(paths)))
    filters.append(
        f"{labels}amix=inputs={len(paths)}:duration=longest:normalize=0,"
        f"atrim=duration={total:.3f}[out]"
    )
    return [
        *args,
        "-filter_complex",
        ";".join(filters),
        "-map",
        "[out]",
        "-ar",
        "48000",
        "-c:a",
        "pcm_s16le",
        str(output),
    ]
